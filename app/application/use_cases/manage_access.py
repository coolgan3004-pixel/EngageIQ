"""Resolve signed-in people to roles and let admins manage access (passwords: see passwords.py)."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.application.interfaces import IAccessRepository
from app.domain.access import (
    AccessDenied,
    AccessRequest,
    AccessRuleViolation,
    AppUser,
    AuditEntry,
    Principal,
    Role,
    domain_allowed,
    normalize_email,
)

_LOGIN_TOUCH_INTERVAL = timedelta(minutes=10)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True)
class UserView:
    """A row on the Admin -> Users page (bootstrap admins from the environment included)."""

    id: int | None
    email: str
    display_name: str | None
    role: Role
    active: bool
    source: str  # "bootstrap" | "user"
    created_by: str | None
    created_at: datetime | None
    last_login_at: datetime | None


class AccessService:
    def __init__(
        self,
        repo: IAccessRepository,
        *,
        admin_emails: frozenset[str],
        allowed_domains: frozenset[str],
        allow_local: bool = False,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._repo = repo
        self._admins = frozenset(normalize_email(e) for e in admin_emails if e.strip())
        self._domains = frozenset(d.strip().lower().lstrip("@") for d in allowed_domains if d.strip())
        self._allow_local = allow_local
        self._now = now

    @property
    def allowed_domains(self) -> frozenset[str]:
        return self._domains

    @property
    def bootstrap_admins(self) -> frozenset[str]:
        return self._admins

    # ------------------------------------------------------------ sign-in
    def resolve(self, email: str, display_name: str | None, *, local: bool = False) -> Principal:
        """Who is this signed-in person and what may they do? Raises AccessDenied for identities
        that may never use the app (wrong domain, guest account, local mode disabled)."""
        if local:
            if not self._allow_local:
                raise AccessDenied("Local mode is disabled on this server - sign in with your e-mail.")
            return Principal(normalize_email(email) or "local", display_name or "Local admin", Role.ADMIN, "local")
        email = normalize_email(email)
        if not domain_allowed(email, self._domains):
            raise AccessDenied(
                f"Sign in with your organisation account ({', '.join('@' + d for d in sorted(self._domains))}).")
        user = self._repo.get_user_by_email(email)
        if user is not None and user.active:
            self._touch(user, display_name)
        if email in self._admins:
            return Principal(email, display_name or (user.display_name if user else None), Role.ADMIN, "bootstrap",
                             user.id if user else None)
        if user is not None and user.active:
            return Principal(email, display_name or user.display_name, user.role, "user", user.id)
        return Principal(email, display_name, None, "none")

    def _touch(self, user: AppUser, display_name: str | None) -> None:
        now = self._now()
        last = user.last_login_at
        if last is not None and last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        if user.id is not None and (last is None or now - last > _LOGIN_TOUCH_INTERVAL):
            self._repo.touch_login(user.id, now, display_name)

    def pending_request(self, principal: Principal) -> AccessRequest | None:
        return self._repo.pending_request(principal.email)

    def request_access(self, principal: Principal, note: str | None = None) -> AccessRequest | None:
        if principal.has_access:
            return None
        existing = self._repo.pending_request(principal.email)
        if existing is not None:
            return existing
        request = self._repo.add_request(principal.email, principal.display_name, (note or "").strip()[:500] or None)
        self._repo.audit(principal.email, "access_requested", principal.email, request.note)
        return request

    def request_access_by_email(self, email: str, display_name: str | None,
                                note: str | None = None) -> AccessRequest | None:
        """Someone who cannot sign in yet asks for access from the sign-in page.
        Returns the new request, or None when there is nothing new (already has access or is pending)."""
        email = normalize_email(email)
        if not _EMAIL.match(email) or not domain_allowed(email, self._domains):
            raise AccessRuleViolation(
                f"Use your organisation e-mail ({', '.join('@' + d for d in sorted(self._domains))}).")
        if email in self._admins:
            return None
        user = self._repo.get_user_by_email(email)
        if (user is not None and user.active) or self._repo.pending_request(email) is not None:
            return None
        name = (display_name or "").strip()[:200] or None
        return self.request_access(Principal(email, name, None, "none"), note)

    # ------------------------------------------------------------ admin
    def list_users(self) -> list[UserView]:
        rows = {u.email: u for u in self._repo.list_users()}
        views = [
            UserView(None, email, rows[email].display_name if email in rows else None, Role.ADMIN, True,
                     "bootstrap", "environment", None, rows[email].last_login_at if email in rows else None)
            for email in sorted(self._admins)
        ]
        views += [
            UserView(u.id, u.email, u.display_name, u.role, u.active, "user", u.created_by, u.created_at,
                     u.last_login_at)
            for u in rows.values() if u.email not in self._admins
        ]
        return views

    def list_requests(self, status: str | None = "pending") -> list[AccessRequest]:
        return self._repo.list_requests(status)

    def audit_log(self, limit: int = 100) -> list[AuditEntry]:
        return self._repo.list_audit(limit)

    def record(self, actor: str, action: str, target: str, detail: str | None = None) -> None:
        self._repo.audit(actor, action, target, detail)

    def get_user(self, user_id: int) -> AppUser:
        return self._user(user_id)

    def get_pending_request(self, request_id: int) -> AccessRequest:
        return self._request(request_id)

    def has_account(self, email: str) -> bool:
        return self._repo.get_user_by_email(normalize_email(email)) is not None

    def add_user(self, actor: Principal, email: str, role: Role, display_name: str | None = None) -> AppUser:
        self._require_admin(actor)
        email = normalize_email(email)
        if not domain_allowed(email, self._domains):
            raise AccessRuleViolation(
                f"Only {', '.join('@' + d for d in sorted(self._domains))} accounts can be given access.")
        if email in self._admins:
            raise AccessRuleViolation(f"{email} is already an admin (configured on the server).")
        existing = self._repo.get_user_by_email(email)
        if existing is not None and existing.id is not None:
            if existing.active and existing.role is role:
                raise AccessRuleViolation(f"{email} already has access as {role.value}.")
            user = self._repo.update_user(existing.id, role=role, active=True, display_name=display_name)
            self._repo.audit(actor.email, "access_updated", email, f"role={role.value}, active=true")
        else:
            user = self._repo.add_user(email, (display_name or "").strip() or None, role, actor.email)
            self._repo.audit(actor.email, "access_granted", email, f"role={role.value}")
        pending = self._repo.pending_request(email)
        if pending is not None and pending.id is not None:
            self._repo.decide_request(pending.id, "approved", actor.email, self._now())
        return user

    def update_user(self, actor: Principal, user_id: int, *, role: Role | None = None,
                    active: bool | None = None) -> AppUser:
        self._require_admin(actor)
        user = self._user(user_id)
        loses_admin = user.role is Role.ADMIN and user.active and (
            (role is not None and role is not Role.ADMIN) or active is False)
        self._guard_change(actor, user, loses_admin)
        updated = self._repo.update_user(user_id, role=role, active=active)
        changes = ", ".join(f"{k}={v}" for k, v in (("role", role.value if role else None), ("active", active))
                            if v is not None)
        self._repo.audit(actor.email, "access_updated", user.email, changes)
        return updated

    def remove_user(self, actor: Principal, user_id: int) -> None:
        self._require_admin(actor)
        user = self._user(user_id)
        self._guard_change(actor, user, user.role is Role.ADMIN and user.active)
        self._repo.delete_user(user_id)
        self._repo.audit(actor.email, "access_removed", user.email, f"was {user.role.value}")

    def approve(self, actor: Principal, request_id: int, role: Role) -> AppUser:
        request = self._request(request_id)
        return self.add_user(actor, request.email, role, request.display_name)

    def deny(self, actor: Principal, request_id: int, note: str | None = None) -> None:
        self._require_admin(actor)
        request = self._request(request_id)
        if request.id is not None:
            self._repo.decide_request(request.id, "denied", actor.email, self._now(), note)
        self._repo.audit(actor.email, "access_denied", request.email, note)

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _require_admin(actor: Principal) -> None:
        if not actor.can(Role.ADMIN):
            raise AccessDenied("Only admins can manage access.")

    def _user(self, user_id: int) -> AppUser:
        user = self._repo.get_user(user_id)
        if user is None:
            raise LookupError("User not found")
        return user

    def _request(self, request_id: int) -> AccessRequest:
        request = self._repo.get_request(request_id)
        if request is None or request.status != "pending":
            raise LookupError("Access request not found or already decided")
        return request

    def _guard_change(self, actor: Principal, user: AppUser, loses_admin: bool) -> None:
        if user.email == actor.email:
            raise AccessRuleViolation("You cannot change or remove your own access - ask another admin.")
        if loses_admin and not self._admins and self._repo.count_active(Role.ADMIN) <= 1:
            raise AccessRuleViolation("This is the last admin - add another admin first.")
