"""SQL storage for access control (users, passwords, access requests, audit log)."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.application.interfaces import Credential
from app.domain.access import AccessRequest, AppUser, AuditEntry, Role, normalize_email
from app.infrastructure.persistence.models import (
    AccessAuditRow,
    AccessRequestRow,
    AppUserRow,
    LoginAttemptRow,
    UserCredentialRow,
    utcnow,
)


def _user(row: AppUserRow) -> AppUser:
    return AppUser(row.id, row.email, row.display_name, Role(row.role), row.active, row.created_by,
                   row.created_at, row.last_login_at)


def _request(row: AccessRequestRow) -> AccessRequest:
    return AccessRequest(row.id, row.email, row.display_name, row.status, row.requested_at, row.decided_by,
                         row.decided_at, row.note)


def _aware(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def _credential(row: UserCredentialRow) -> Credential:
    return Credential(row.email, row.password_hash, row.must_change, row.failed_attempts, _aware(row.locked_until),
                      _aware(row.changed_at), _aware(row.sessions_valid_after), row.seed_hash)


class SqlCredentialRepository:
    """Implements ICredentialRepository."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    @staticmethod
    def _row(s: Session, email: str) -> UserCredentialRow | None:
        return s.scalar(select(UserCredentialRow).where(UserCredentialRow.email == normalize_email(email)))

    def get(self, email: str) -> Credential | None:
        with self._sessions() as s:
            row = self._row(s, email)
            return _credential(row) if row else None

    def list_all(self) -> list[Credential]:
        with self._sessions() as s:
            return [_credential(r) for r in s.scalars(select(UserCredentialRow))]

    def set_password(self, email: str, password_hash: str, *, must_change: bool, at: datetime) -> None:
        with self._sessions.begin() as s:
            row = self._row(s, email)
            if row is None:
                row = UserCredentialRow(email=normalize_email(email))
                s.add(row)
            row.password_hash = password_hash
            row.must_change = must_change
            row.failed_attempts = 0
            row.locked_until = None
            row.changed_at = at
            row.sessions_valid_after = at

    def mark_seeded(self, email: str, seed_hash: str) -> None:
        with self._sessions.begin() as s:
            row = self._row(s, email)
            if row is not None:
                row.seed_hash = seed_hash

    def record_failure(self, email: str, at: datetime, *, lock_after: int, lock_until: datetime) -> Credential:
        with self._sessions.begin() as s:
            row = self._row(s, email)
            if row is None:
                raise LookupError(email)
            row.failed_attempts += 1
            if row.failed_attempts >= lock_after:
                row.locked_until = lock_until
                row.failed_attempts = 0
            s.flush()
            return _credential(row)

    def record_success(self, email: str) -> None:
        with self._sessions.begin() as s:
            row = self._row(s, email)
            if row is not None:
                row.failed_attempts = 0
                row.locked_until = None

    def delete(self, email: str) -> None:
        with self._sessions.begin() as s:
            row = self._row(s, email)
            if row is not None:
                s.delete(row)

    def add_attempt(self, email: str, client_ip: str | None, success: bool, at: datetime) -> None:
        with self._sessions.begin() as s:
            s.add(LoginAttemptRow(at=at, email=normalize_email(email)[:254],
                                  client_ip=(client_ip or None) and client_ip[:64], success=success))

    def failures_since(self, client_ip: str, since: datetime) -> int:
        with self._sessions() as s:
            return int(s.scalar(
                select(func.count()).select_from(LoginAttemptRow)
                .where(LoginAttemptRow.client_ip == client_ip[:64], LoginAttemptRow.at >= since,
                       LoginAttemptRow.success.is_(False))
            ) or 0)

    def purge_attempts(self, before: datetime) -> None:
        with self._sessions.begin() as s:
            s.execute(delete(LoginAttemptRow).where(LoginAttemptRow.at < before))


class SqlAccessRepository:
    """Implements IAccessRepository."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    # ------------------------------------------------------------ users
    def get_user_by_email(self, email: str) -> AppUser | None:
        with self._sessions() as s:
            row = s.scalar(select(AppUserRow).where(AppUserRow.email == normalize_email(email)))
            return _user(row) if row else None

    def get_user(self, user_id: int) -> AppUser | None:
        with self._sessions() as s:
            row = s.get(AppUserRow, user_id)
            return _user(row) if row else None

    def list_users(self) -> list[AppUser]:
        with self._sessions() as s:
            return [_user(r) for r in s.scalars(select(AppUserRow).order_by(AppUserRow.email))]

    def add_user(self, email: str, display_name: str | None, role: Role, created_by: str) -> AppUser:
        with self._sessions.begin() as s:
            row = AppUserRow(email=normalize_email(email), display_name=display_name, role=role.value,
                             active=True, created_by=created_by, created_at=utcnow())
            s.add(row)
            s.flush()
            return _user(row)

    def update_user(self, user_id: int, *, role: Role | None = None, active: bool | None = None,
                    display_name: str | None = None) -> AppUser:
        with self._sessions.begin() as s:
            row = s.get(AppUserRow, user_id)
            if row is None:
                raise LookupError(user_id)
            if role is not None:
                row.role = role.value
            if active is not None:
                row.active = active
            if display_name:
                row.display_name = display_name
            s.flush()
            return _user(row)

    def delete_user(self, user_id: int) -> None:
        with self._sessions.begin() as s:
            row = s.get(AppUserRow, user_id)
            if row is not None:
                s.delete(row)

    def touch_login(self, user_id: int, at: datetime, display_name: str | None) -> None:
        with self._sessions.begin() as s:
            row = s.get(AppUserRow, user_id)
            if row is not None:
                row.last_login_at = at
                if display_name and not row.display_name:
                    row.display_name = display_name

    def count_active(self, role: Role) -> int:
        with self._sessions() as s:
            return int(s.scalar(select(func.count()).select_from(AppUserRow)
                                .where(AppUserRow.role == role.value, AppUserRow.active.is_(True))) or 0)

    # ------------------------------------------------------------ access requests
    def pending_request(self, email: str) -> AccessRequest | None:
        with self._sessions() as s:
            row = s.scalar(select(AccessRequestRow).where(AccessRequestRow.email == normalize_email(email),
                                                          AccessRequestRow.status == "pending"))
            return _request(row) if row else None

    def add_request(self, email: str, display_name: str | None, note: str | None) -> AccessRequest:
        with self._sessions.begin() as s:
            row = AccessRequestRow(email=normalize_email(email), display_name=display_name, status="pending",
                                   requested_at=utcnow(), note=note)
            s.add(row)
            s.flush()
            return _request(row)

    def get_request(self, request_id: int) -> AccessRequest | None:
        with self._sessions() as s:
            row = s.get(AccessRequestRow, request_id)
            return _request(row) if row else None

    def list_requests(self, status: str | None = None, limit: int = 100) -> list[AccessRequest]:
        with self._sessions() as s:
            query = select(AccessRequestRow).order_by(AccessRequestRow.requested_at.desc()).limit(limit)
            if status:
                query = query.where(AccessRequestRow.status == status)
            return [_request(r) for r in s.scalars(query)]

    def decide_request(self, request_id: int, status: str, decided_by: str, at: datetime,
                       note: str | None = None) -> None:
        with self._sessions.begin() as s:
            row = s.get(AccessRequestRow, request_id)
            if row is not None:
                row.status, row.decided_by, row.decided_at = status, decided_by, at
                if note:
                    row.note = note

    # ------------------------------------------------------------ audit
    def audit(self, actor: str, action: str, target: str, detail: str | None = None) -> None:
        with self._sessions.begin() as s:
            s.add(AccessAuditRow(at=utcnow(), actor=actor, action=action, target=target, detail=detail))

    def list_audit(self, limit: int = 100) -> list[AuditEntry]:
        with self._sessions() as s:
            rows = s.scalars(select(AccessAuditRow).order_by(AccessAuditRow.id.desc()).limit(limit))
            return [AuditEntry(r.at, r.actor, r.action, r.target, r.detail) for r in rows]
