from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.application.use_cases.manage_access import AccessService
from app.domain.access import AccessDenied, AccessRuleViolation, Principal, Role, domain_allowed
from app.infrastructure.persistence.access_repository import SqlAccessRepository
from app.infrastructure.persistence.database import create_db_engine, create_schema, session_factory

NOW = datetime(2026, 11, 9, 10, 0, tzinfo=timezone.utc)

# //comment test
@pytest.fixture()
def repo() -> Iterator[SqlAccessRepository]:
    engine = create_db_engine("sqlite://")
    create_schema(engine)
    factory: sessionmaker[Session] = session_factory(engine)
    yield SqlAccessRepository(factory)
    engine.dispose()


def service(repo: SqlAccessRepository, admins: frozenset[str] = frozenset({"boot@relevantz.com"}),
            **kw: object) -> AccessService:
    clock = {"now": NOW}
    svc = AccessService(repo, admin_emails=admins, allowed_domains=frozenset({"relevantz.com"}),
                        now=lambda: clock["now"], **kw)  # type: ignore[arg-type]
    svc.clock = clock  # type: ignore[attr-defined]
    return svc


def test_domain_rules() -> None:
    allowed = frozenset({"relevantz.com"})
    assert domain_allowed(" A.B@Relevantz.com ", allowed)
    assert not domain_allowed("a@relevantz.com.evil.io", allowed)
    assert not domain_allowed("x_gmail.com#EXT#@relevantz.com", allowed)  # Entra guest
    assert not domain_allowed("no-at-sign", allowed)


def test_resolve_bootstrap_user_unknown_and_local(repo: SqlAccessRepository) -> None:
    svc = service(repo)
    boot = svc.resolve("Boot@Relevantz.com", "Boot")
    assert boot.role is Role.ADMIN and boot.source == "bootstrap" and boot.email == "boot@relevantz.com"
    unknown = svc.resolve("new@relevantz.com", "New")
    assert unknown.role is None and not unknown.has_access and unknown.source == "none"
    with pytest.raises(AccessDenied):
        svc.resolve("x@other.com", None)
    with pytest.raises(AccessDenied, match="Local mode is disabled"):
        svc.resolve("me", None, local=True)
    local = service(repo, allow_local=True).resolve("me@laptop", None, local=True)
    assert local.role is Role.ADMIN and local.source == "local"


def test_login_is_recorded_at_most_every_ten_minutes(repo: SqlAccessRepository) -> None:
    svc = service(repo)
    admin = svc.resolve("boot@relevantz.com", None)
    user = svc.add_user(admin, "v@relevantz.com", Role.VIEWER)
    svc.resolve("v@relevantz.com", "Vee")
    first = repo.get_user(user.id or 0)
    assert first is not None and first.last_login_at is not None and first.display_name == "Vee"
    svc.clock["now"] = NOW + timedelta(minutes=5)  # type: ignore[attr-defined]
    svc.resolve("v@relevantz.com", None)
    assert repo.get_user(user.id or 0).last_login_at == first.last_login_at  # type: ignore[union-attr]


def test_cannot_remove_the_last_admin_without_bootstrap_admins(repo: SqlAccessRepository) -> None:
    seed = service(repo)
    root = seed.resolve("boot@relevantz.com", None)
    only = seed.add_user(root, "only@relevantz.com", Role.ADMIN)
    other = seed.add_user(root, "other@relevantz.com", Role.MANAGER)
    svc = service(repo, admins=frozenset())  # bootstrap admin removed from the environment
    acting = Principal("someone@relevantz.com", None, Role.ADMIN, "user", None)
    with pytest.raises(AccessRuleViolation, match="last admin"):
        svc.update_user(acting, only.id or 0, role=Role.VIEWER)
    with pytest.raises(AccessRuleViolation, match="last admin"):
        svc.remove_user(acting, only.id or 0)
    svc.update_user(acting, other.id or 0, role=Role.ADMIN)
    svc.update_user(acting, only.id or 0, active=False)  # fine now: another admin exists


def test_only_admins_manage_access_and_requests_flow(repo: SqlAccessRepository) -> None:
    svc = service(repo)
    viewer = Principal("v@relevantz.com", None, Role.VIEWER, "user", 1)
    with pytest.raises(AccessDenied):
        svc.add_user(viewer, "x@relevantz.com", Role.VIEWER)
    newbie = svc.resolve("n@relevantz.com", "N")
    first = svc.request_access(newbie, "  please  ")
    assert first is not None and first.note == "please"
    duplicate = svc.request_access(newbie)
    assert duplicate is not None and duplicate.id == first.id  # no duplicates
    admin = svc.resolve("boot@relevantz.com", None)
    svc.deny(admin, first.id or 0, "not on the account")
    assert svc.list_requests() == []
    with pytest.raises(LookupError):
        svc.approve(admin, first.id or 0, Role.VIEWER)  # already decided
    again = svc.request_access(newbie)
    assert again is not None and again.id != first.id
    svc.approve(admin, again.id or 0, Role.MANAGER)
    assert svc.resolve("n@relevantz.com", None).role is Role.MANAGER
    actions = [a.action for a in svc.audit_log()]
    assert actions[:2] == ["access_granted", "access_requested"] and "access_denied" in actions


def test_public_request_by_email(repo: SqlAccessRepository) -> None:
    svc = service(repo)
    first = svc.request_access_by_email(" New@Relevantz.com ", " New Person ", "DM for MSB")
    assert first is not None and first.email == "new@relevantz.com" and first.display_name == "New Person"
    assert svc.request_access_by_email("new@relevantz.com", None) is None  # already pending: no second e-mail
    assert svc.request_access_by_email("boot@relevantz.com", None) is None  # bootstrap admin
    admin = svc.resolve("boot@relevantz.com", None)
    svc.approve(admin, first.id or 0, Role.VIEWER)
    assert svc.request_access_by_email("new@relevantz.com", None) is None  # has access now
    for bad in ("x@gmail.com", "not an email@relevantz.com", "nobody"):
        with pytest.raises(AccessRuleViolation):
            svc.request_access_by_email(bad, None)
