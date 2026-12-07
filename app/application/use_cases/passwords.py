"""Sign-in with e-mail + password, kept entirely in EngageIQ's own database.

- Passwords are stored only as scrypt hashes.
- New users get a temporary password from an admin and must choose their own at first sign-in.
- 5 wrong passwords lock the account for 15 minutes, and each network is throttled.
- Changing or resetting a password signs out that person's other sessions.
- Bootstrap admins (ENGAGEIQ_ADMIN_EMAILS) get their initial password from
  ENGAGEIQ_ADMIN_PASSWORD_HASH. A new hash is applied once, which is how a forgotten admin password
  is reset (re-deploy with a new one).
"""

from __future__ import annotations

import logging
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.application.interfaces import Credential, ICredentialRepository, IPasswordHasher
from app.application.use_cases.manage_access import AccessService
from app.domain.access import AccessDenied, AccessRuleViolation, Principal, Role, normalize_email

logger = logging.getLogger(__name__)

MIN_LENGTH = 10
MAX_LENGTH = 128
MAX_FAILURES = 5
LOCK_FOR = timedelta(minutes=15)
IP_WINDOW = timedelta(minutes=15)
MAX_IP_FAILURES = 20
GENERIC_FAILURE = "Wrong e-mail or password."
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_TEMP_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"  # no 0/O, 1/l/I


class SignInError(ValueError):
    """Wrong credentials or bad input (message is safe to show)."""


class RateLimited(SignInError):
    pass


class PasswordPolicyError(ValueError):
    pass


@dataclass(frozen=True)
class LoginResult:
    email: str
    display_name: str | None
    must_change_password: bool
    session_since: int  # epoch ms; sessions opened before the last password change are refused


@dataclass(frozen=True)
class PasswordStatus:
    state: str  # "set" | "temporary" | "none"
    locked_until: datetime | None


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _ms(value: datetime) -> int:
    return int(_utc(value).timestamp() * 1000)


def temporary_password() -> str:
    """Like ``Hk7m-p9Qr-T4wz``: easy to read out or paste, 71 bits of randomness."""
    groups = ("".join(secrets.choice(_TEMP_ALPHABET) for _ in range(4)) for _ in range(3))
    return "-".join(groups)


class PasswordService:
    def __init__(
        self,
        repo: ICredentialRepository,
        hasher: IPasswordHasher,
        access: AccessService,
        *,
        admin_password_hash: str | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._repo = repo
        self._hasher = hasher
        self._access = access
        self._seed = (admin_password_hash or "").strip() or None
        self._now = now
        self._dummy = hasher.hash(secrets.token_urlsafe(16))  # equal timing for unknown accounts

    def _stamp(self) -> datetime:
        return self._now()

    # ------------------------------------------------------------ bootstrap admins
    def seed_bootstrap_admins(self) -> None:
        if self._seed is None:
            return
        if not self._hasher.is_hash(self._seed):
            logger.error("ENGAGEIQ_ADMIN_PASSWORD_HASH is not a password hash - create one with "
                         "'python scripts/hash_password.py'. Ignored.")
            return
        for email in sorted(self._access.bootstrap_admins):
            current = self._repo.get(email)
            if current is not None and current.seed_hash == self._seed:
                continue
            self._repo.set_password(email, self._seed, must_change=False, at=self._stamp())
            self._repo.mark_seeded(email, self._seed)
            self._access.record("server", "password_set", email, "initial admin password from server settings")
            logger.info("Admin password for %s set from ENGAGEIQ_ADMIN_PASSWORD_HASH", email)

    # ------------------------------------------------------------ sign-in
    def login(self, email: str, password: str, client_ip: str | None) -> LoginResult:
        email = normalize_email(email)
        now = self._now()
        self._repo.purge_attempts(now - timedelta(days=1))
        if client_ip and self._repo.failures_since(client_ip, now - IP_WINDOW) >= MAX_IP_FAILURES:
            raise RateLimited("Too many failed sign-ins from this network. Try again in 15 minutes.")
        if not password or len(password) > MAX_LENGTH or not _EMAIL.match(email):
            raise SignInError(GENERIC_FAILURE)

        credential = self._repo.get(email)
        if credential is None:
            self._hasher.verify(self._dummy, password)
            self._repo.add_attempt(email, client_ip, False, now)
            raise SignInError(GENERIC_FAILURE)
        if credential.locked_until is not None and _utc(credential.locked_until) > now:
            self._repo.add_attempt(email, client_ip, False, now)
            raise RateLimited(self._locked_message(credential, now))
        if not self._hasher.verify(credential.password_hash, password):
            self._repo.add_attempt(email, client_ip, False, now)
            updated = self._repo.record_failure(email, now, lock_after=MAX_FAILURES, lock_until=now + LOCK_FOR)
            if updated.locked_until is not None and _utc(updated.locked_until) > now:
                raise RateLimited(self._locked_message(updated, now))
            left = MAX_FAILURES - updated.failed_attempts
            raise SignInError(GENERIC_FAILURE + (f" {left} attempt(s) left before a 15-minute lock." if left <= 2 else ""))

        principal = self._access.resolve(email, None)
        if not principal.has_access:
            self._repo.add_attempt(email, client_ip, False, now)
            if self._access.pending_request(principal) is not None:
                raise AccessDenied("Your access request is waiting for an admin's approval.")
            raise AccessDenied("Your EngageIQ access is disabled - contact your EngageIQ admin.")
        self._repo.record_success(email)
        self._repo.add_attempt(email, client_ip, True, now)
        return LoginResult(email, principal.display_name, credential.must_change, _ms(now))

    @staticmethod
    def _locked_message(credential: Credential, now: datetime) -> str:
        assert credential.locked_until is not None
        minutes = max(1, int((_utc(credential.locked_until) - now).total_seconds() // 60) + 1)
        return (f"Too many wrong passwords - this account is locked for {minutes} more minute(s). "
                "An admin can reset your password.")

    def session_state(self, email: str, since: int | None) -> tuple[bool, bool]:
        """(session still valid, must change password) for a session opened at ``since`` (epoch ms)."""
        credential = self._repo.get(email)
        if credential is None:
            return True, False
        valid_after = credential.sessions_valid_after
        valid = valid_after is None or (since or 0) >= _ms(valid_after)
        return valid, credential.must_change

    # ------------------------------------------------------------ changing passwords
    def change_password(self, principal: Principal, current: str, new: str) -> int:
        """The signed-in person changes their own password. Returns the new session start."""
        if principal.source == "local":
            raise PasswordPolicyError("Local mode has no passwords.")
        credential = self._repo.get(principal.email)
        if credential is None:
            raise PasswordPolicyError("Your account has no password yet - ask an admin to reset it.")
        now = self._now()
        if credential.locked_until is not None and _utc(credential.locked_until) > now:
            raise RateLimited(self._locked_message(credential, now))
        if not self._hasher.verify(credential.password_hash, current or ""):
            self._repo.record_failure(principal.email, now, lock_after=MAX_FAILURES, lock_until=now + LOCK_FOR)
            raise PasswordPolicyError("Your current password is not correct.")
        self.check_policy(principal.email, new)
        if self._hasher.verify(credential.password_hash, new):
            raise PasswordPolicyError("Choose a password that is different from the current one.")
        at = self._stamp()
        self._repo.set_password(principal.email, self._hasher.hash(new), must_change=False, at=at)
        self._access.record(principal.email, "password_changed", principal.email)
        return _ms(at)

    @staticmethod
    def check_policy(email: str, password: str) -> None:
        if len(password) < MIN_LENGTH:
            raise PasswordPolicyError(f"Use at least {MIN_LENGTH} characters.")
        if len(password) > MAX_LENGTH:
            raise PasswordPolicyError(f"Use at most {MAX_LENGTH} characters.")
        if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
            raise PasswordPolicyError("Use at least one letter and one number.")
        name = normalize_email(email).partition("@")[0]
        if len(name) >= 4 and name in password.lower():
            raise PasswordPolicyError("Don't use your e-mail name in the password.")

    def reset(self, actor: Principal, email: str) -> str:
        """An admin issues a new temporary password (shown once). Signs the person out everywhere."""
        if not actor.can(Role.ADMIN):
            raise AccessDenied("Only admins can reset passwords.")
        email = normalize_email(email)
        if email == actor.email:
            raise AccessRuleViolation("Use 'Change password' in your own menu for your account.")
        if email in self._access.bootstrap_admins:
            raise AccessRuleViolation(
                "Server admins' passwords are reset by re-deploying with a new admin password.")
        password = temporary_password()
        self._repo.set_password(email, self._hasher.hash(password), must_change=True, at=self._stamp())
        self._access.record(actor.email, "password_reset", email, "temporary password issued")
        return password

    def ensure(self, actor: Principal, email: str) -> str | None:
        """For a newly added user: a temporary password, unless they already have one."""
        if self._repo.get(email) is not None or normalize_email(email) in self._access.bootstrap_admins:
            return None
        return self.reset(actor, email)

    def forget(self, email: str) -> None:
        self._repo.delete(email)

    def set_for_request(self, email: str, password: str) -> None:
        """The requester's own password; it works once an admin approves the request."""
        if self._repo.get(email) is None:
            self._repo.set_password(normalize_email(email), self._hasher.hash(password), must_change=False,
                                    at=self._stamp())

    def statuses(self) -> dict[str, PasswordStatus]:
        now = self._now()
        return {
            c.email: PasswordStatus(
                "temporary" if c.must_change else "set",
                c.locked_until if c.locked_until is not None and _utc(c.locked_until) > now else None,
            )
            for c in self._repo.list_all()
        }
