from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.application.use_cases.manage_access import AccessService
from app.application.use_cases.passwords import (
    PasswordPolicyError,
    PasswordService,
    RateLimited,
    SignInError,
    temporary_password,
)
from app.domain.access import AccessDenied, AccessRuleViolation, Principal, Role
from app.infrastructure.persistence.access_repository import SqlAccessRepository, SqlCredentialRepository
from app.infrastructure.persistence.database import create_db_engine, create_schema, session_factory
from app.infrastructure.security.passwords import ScryptPasswordHasher

T0 = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
BOSS = "boss@relevantz.com"
MEMBER = "member@relevantz.com"
FAST = ScryptPasswordHasher(n=2**10)  # cheap hashing keeps the tests fast


@pytest.fixture()
def sessions() -> Iterator[sessionmaker[Session]]:
    engine = create_db_engine("sqlite://")
    create_schema(engine)
    yield session_factory(engine)
    engine.dispose()


def make(sessions: sessionmaker[Session], seed: str | None = None
         ) -> tuple[PasswordService, AccessService, Principal, dict[str, datetime]]:
    clock = {"now": T0}
    access = AccessService(SqlAccessRepository(sessions), admin_emails=frozenset({BOSS}),
                           allowed_domains=frozenset({"relevantz.com"}), now=lambda: clock["now"])
    service = PasswordService(SqlCredentialRepository(sessions), FAST, access, admin_password_hash=seed,
                              now=lambda: clock["now"])
    return service, access, access.resolve(BOSS, None), clock


def test_hasher_round_trip_and_format() -> None:
    hasher = ScryptPasswordHasher()
    stored = hasher.hash("Correct horse 42")
    assert stored.startswith("scrypt$16384$8$1$") and hasher.is_hash(stored)
    assert hasher.verify(stored, "Correct horse 42") and not hasher.verify(stored, "correct horse 42")
    assert hasher.hash("same") != hasher.hash("same")  # salted
    assert not hasher.verify("garbage", "x") and not hasher.is_hash("plain-password")


def test_temporary_password_shape() -> None:
    value = temporary_password()
    assert len(value) == 14 and value.count("-") == 2 and not set(value) & set("0O1lI")


def test_new_user_gets_temporary_password_and_must_change_it(sessions: sessionmaker[Session]) -> None:
    service, access, boss, clock = make(sessions)
    access.add_user(boss, MEMBER, Role.VIEWER)
    temp = service.ensure(boss, MEMBER)
    assert temp is not None and service.ensure(boss, MEMBER) is None  # only once
    result = service.login(" Member@Relevantz.com ", temp, "1.2.3.4")
    assert result.email == MEMBER and result.must_change_password
    assert service.session_state(MEMBER, result.session_since) == (True, True)

    member = access.resolve(MEMBER, None)
    with pytest.raises(PasswordPolicyError, match="current password"):
        service.change_password(member, "wrong", "Brand new pass 1")
    with pytest.raises(PasswordPolicyError, match="10 characters"):
        service.change_password(member, temp, "short1")
    with pytest.raises(PasswordPolicyError, match="letter and one number"):
        service.change_password(member, temp, "onlyletters here")
    with pytest.raises(PasswordPolicyError, match="e-mail name"):
        service.change_password(member, temp, "member-2026-pass")
    clock["now"] += timedelta(seconds=5)
    since = service.change_password(member, temp, "Brand new pass 1")
    assert service.session_state(MEMBER, since) == (True, False)
    assert service.session_state(MEMBER, result.session_since)[0] is False  # older session signed out
    with pytest.raises(SignInError):
        service.login(MEMBER, temp, None)
    assert not service.login(MEMBER, "Brand new pass 1", None).must_change_password


def test_wrong_passwords_lock_the_account(sessions: sessionmaker[Session]) -> None:
    service, access, boss, clock = make(sessions)
    access.add_user(boss, MEMBER, Role.MANAGER)
    temp = service.ensure(boss, MEMBER)
    assert temp
    for _ in range(4):
        with pytest.raises(SignInError) as err:
            service.login(MEMBER, "nope", None)
        assert not isinstance(err.value, RateLimited)
    with pytest.raises(RateLimited, match="locked"):
        service.login(MEMBER, "nope", None)
    with pytest.raises(RateLimited, match="locked"):
        service.login(MEMBER, temp, None)  # even the right password while locked
    assert service.statuses()[MEMBER].locked_until is not None
    clock["now"] += timedelta(minutes=16)
    assert service.login(MEMBER, temp, None).email == MEMBER


def test_unknown_accounts_and_networks_are_throttled(sessions: sessionmaker[Session]) -> None:
    service, *_ = make(sessions)
    with pytest.raises(SignInError, match="Wrong e-mail or password"):
        service.login("nobody@relevantz.com", "whatever123", "9.9.9.9")
    with pytest.raises(SignInError):
        service.login("not-an-email", "whatever123", "9.9.9.9")
    for _ in range(19):
        with pytest.raises(SignInError):
            service.login("nobody@relevantz.com", "x", "9.9.9.9")
    with pytest.raises(RateLimited, match="network"):
        service.login("nobody@relevantz.com", "x", "9.9.9.9")
    with pytest.raises(SignInError) as other:
        service.login("nobody@relevantz.com", "x", "8.8.8.8")
    assert not isinstance(other.value, RateLimited)


def test_disabled_users_cannot_sign_in_and_reset_rules(sessions: sessionmaker[Session]) -> None:
    service, access, boss, _ = make(sessions)
    user = access.add_user(boss, MEMBER, Role.VIEWER)
    temp = service.ensure(boss, MEMBER)
    assert temp and user.id is not None
    access.update_user(boss, user.id, active=False)
    with pytest.raises(AccessDenied, match="disabled"):
        service.login(MEMBER, temp, None)
    with pytest.raises(AccessRuleViolation, match="own"):
        service.reset(boss, BOSS)
    viewer = Principal(MEMBER, None, Role.VIEWER, "user")
    with pytest.raises(AccessDenied):
        service.reset(viewer, "x@relevantz.com")
    new_temp = service.reset(boss, MEMBER)
    assert new_temp != temp and service.statuses()[MEMBER].state == "temporary"
    service.forget(MEMBER)
    assert MEMBER not in service.statuses()


def test_bootstrap_admin_password_from_settings_and_redeploy_reset(sessions: sessionmaker[Session]) -> None:
    first = FAST.hash("Initial admin 1")
    service, access, boss, clock = make(sessions, seed=first)
    service.seed_bootstrap_admins()
    login = service.login(BOSS, "Initial admin 1", None)
    assert login.must_change_password is False
    clock["now"] += timedelta(seconds=5)
    service.change_password(boss, "Initial admin 1", "Changed admin 2")
    service.seed_bootstrap_admins()  # same setting again (restart / redeploy): keeps the changed password
    assert service.login(BOSS, "Changed admin 2", None).email == BOSS

    other = Principal("admin2@relevantz.com", None, Role.ADMIN, "user")
    with pytest.raises(AccessRuleViolation, match="re-deploying"):
        service.reset(other, BOSS)

    second = FAST.hash("Recovered admin 3")
    service2 = PasswordService(SqlCredentialRepository(sessions), FAST, access, admin_password_hash=second,
                               now=lambda: clock["now"] + timedelta(seconds=10))
    service2.seed_bootstrap_admins()  # new hash = forgotten-password reset
    assert service2.login(BOSS, "Recovered admin 3", None).email == BOSS
    with pytest.raises(SignInError):
        service2.login(BOSS, "Changed admin 2", None)
    assert [a.action for a in access.audit_log()][:2] == ["password_set", "password_changed"]


def test_invalid_seed_is_ignored(sessions: sessionmaker[Session]) -> None:
    service, *_ = make(sessions, seed="plain text password")
    service.seed_bootstrap_admins()
    assert service.statuses() == {}
