"""Who may use EngageIQ and what they may do.

Identity (who you are) comes from signing in with e-mail + password. Access (whether you may use the app
and with which role) is granted inside EngageIQ by an admin. Bootstrap admins configured in the
environment always have access so nobody can lock the organisation out.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    MANAGER = "manager"
    VIEWER = "viewer"

    @property
    def rank(self) -> int:
        return {Role.VIEWER: 1, Role.MANAGER: 2, Role.ADMIN: 3}[self]

    def allows(self, required: Role) -> bool:
        return self.rank >= required.rank


ROLE_LABELS = {Role.ADMIN: "Admin", Role.MANAGER: "Engagement Manager", Role.VIEWER: "Viewer"}


class AccessDenied(PermissionError):
    """The request is not allowed (message is safe to show)."""


class AccessRuleViolation(ValueError):
    """An admin change that would break an access rule (message is safe to show)."""


def normalize_email(email: str) -> str:
    return email.strip().lower()


def email_domain(email: str) -> str:
    return normalize_email(email).rpartition("@")[2]


def domain_allowed(email: str, allowed: frozenset[str]) -> bool:
    """Empty allow-list = any domain (only sensible when the identity provider is single-tenant)."""
    email = normalize_email(email)
    if "@" not in email or "#ext#" in email:  # Entra guest accounts look like user_x.com#EXT#@tenant
        return False
    return not allowed or email_domain(email) in allowed


@dataclass(frozen=True)
class AppUser:
    id: int | None
    email: str
    display_name: str | None
    role: Role
    active: bool = True
    created_by: str | None = None
    created_at: datetime | None = None
    last_login_at: datetime | None = None


@dataclass(frozen=True)
class AccessRequest:
    id: int | None
    email: str
    display_name: str | None
    status: str = "pending"  # pending | approved | denied
    requested_at: datetime | None = None
    decided_by: str | None = None
    decided_at: datetime | None = None
    note: str | None = None


@dataclass(frozen=True)
class AuditEntry:
    at: datetime
    actor: str
    action: str
    target: str
    detail: str | None = None


@dataclass(frozen=True)
class Principal:
    """The signed-in person as seen by the API. ``role`` is None when they have no access."""

    email: str
    display_name: str | None
    role: Role | None
    source: str  # "bootstrap" | "user" | "local" | "none"
    user_id: int | None = None
    must_change_password: bool = False  # signed in with a temporary password: may only change it

    @property
    def has_access(self) -> bool:
        return self.role is not None

    def can(self, required: Role) -> bool:
        return self.role is not None and self.role.allows(required)

    @property
    def label(self) -> str:
        return self.display_name or self.email
