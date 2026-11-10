"""Ports implemented by the infrastructure layer. The application depends only on these."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from app.application.dto import (
    DiscoveredFolder,
    MetricsWorkbookConfig,
    ProjectSources,
    ProjectSummary,
    RuleDefinition,
    SourceFile,
    SourceStatus,
    SprintMetricsData,
    SprintProgress,
    StatusMapping,
)
from app.application.risk_engine.executor import RuleExecutionRecord
from app.domain.access import AccessRequest, AppUser, AuditEntry, Role
from app.domain.entities import (
    ActionItem,
    Project,
    Sprint,
    SprintMembership,
    StandupMeeting,
    WorkItem,
)
from app.domain.problem import Problem, ProblemEvent


class SourceUnavailableError(Exception):
    """A configured source could not be reached or read."""


class SourceParseError(Exception):
    """A source was read but its content could not be interpreted."""


class StaleSourceError(SourceParseError):
    """The file is a stale copy (e.g. minutes dated weeks before the file date) - skip it."""


class IClock(Protocol):
    def today(self) -> date: ...

    def today_for(self, project: Project) -> date: ...

    def now(self) -> datetime: ...

    @property
    def is_simulated(self) -> bool: ...


class IProjectCatalog(Protocol):
    def load(self) -> list[ProjectSources]: ...

    def discovery_report(self) -> list[DiscoveredFolder]: ...


class IRuleConfigProvider(Protocol):
    def rules_for(self, project_code: str) -> Mapping[str, RuleDefinition]: ...


class IFileProvider(Protocol):
    """Read-only access to files (local OneDrive sync folder or Microsoft Graph)."""

    def folder_exists(self, folder: str) -> bool: ...

    def list_files(self, folder: str, patterns: Sequence[str]) -> list[SourceFile]: ...

    def describe(self, path: str) -> SourceFile: ...

    def read_bytes(self, path: str) -> bytes: ...


class ISprintMetricsReader(Protocol):
    def read(
        self,
        content: bytes,
        *,
        config: MetricsWorkbookConfig,
        mapping: StatusMapping,
        project: Project,
        reference: str,
        qa_content: bytes | None = None,
    ) -> SprintMetricsData: ...


class IMOMParser(Protocol):
    @property
    def label(self) -> str:
        """Parser version recorded on each MOM; a change triggers re-reading old files."""
        ...

    def parse(
        self, text: str, *, project: Project, file_name: str, source_ref: str
    ) -> StandupMeeting: ...

    def meeting_date_hint(self, file_name: str) -> date | None:
        """Cheap date guess from the file name, used to skip files outside the look-back."""
        ...

    def candidate_names(self, text: str) -> list[str]:
        """Names of people giving updates in the minutes (used to grow the roster)."""
        ...


class IHistoryRepository(Protocol):
    def upsert_project(self, sources: ProjectSources, today: date, *, sync_team: bool = True) -> None: ...

    def is_document_processed(
        self, project_code: str, file: SourceFile, processor: str | None = None
    ) -> bool:
        """True if this exact file version was processed (by ``processor``, when given)."""
        ...

    def record_document(
        self,
        project_code: str,
        kind: str,
        file: SourceFile,
        status: str,
        error: str | None = None,
    ) -> None: ...

    def save_standup(self, project_code: str, file: SourceFile, meeting: StandupMeeting) -> None: ...

    def load_standups(self, project_code: str, since: date) -> list[StandupMeeting]: ...

    def load_action_items(self, project_code: str) -> list[ActionItem]: ...

    def save_sprints(self, project_code: str, sprints: Iterable[Sprint], today: date) -> None: ...

    def observe_work_items(
        self, project_code: str, items: Iterable[WorkItem], today: date
    ) -> dict[str, date]: ...

    def save_memberships(
        self, project_code: str, memberships: Iterable[SprintMembership], today: date
    ) -> None: ...

    def load_memberships(self, project_code: str) -> list[SprintMembership]: ...

    def save_sprint_snapshot(
        self, project_code: str, progress: SprintProgress, today: date
    ) -> None: ...

    def save_summary(self, summary: ProjectSummary) -> None: ...

    def latest_summaries(self) -> list[ProjectSummary]: ...

    def sprint_items(self, project_code: str, sprint_key: str) -> list[WorkItem]: ...

    def sprint_history(self, project_code: str) -> list[Sprint]: ...


class IProblemRepository(Protocol):
    def get(self, problem_id: int) -> Problem | None: ...

    def get_by_fingerprints(self, fingerprints: Iterable[str]) -> dict[str, Problem]: ...

    def list_unresolved(self, project_code: str | None = None) -> list[Problem]: ...

    def list_resolved_since(self, since: date) -> list[Problem]: ...

    def save(self, problem: Problem) -> Problem: ...

    def events(self, problem_id: int) -> list[ProblemEvent]: ...


class ISyncRunRepository(Protocol):
    def start(self, run_date: date, trigger: str, started_at: datetime) -> int: ...

    def finish(self, run_id: int, status: str, finished_at: datetime, message: str) -> None: ...

    def record_source_statuses(
        self, run_id: int, project_code: str, statuses: Sequence[SourceStatus]
    ) -> None: ...

    def record_rule_executions(
        self, run_id: int, project_code: str, records: Sequence[RuleExecutionRecord]
    ) -> None: ...

    def last_finished_at(self) -> datetime | None: ...


class IAccessRepository(Protocol):
    def get_user_by_email(self, email: str) -> AppUser | None: ...

    def get_user(self, user_id: int) -> AppUser | None: ...

    def list_users(self) -> list[AppUser]: ...

    def add_user(self, email: str, display_name: str | None, role: Role, created_by: str) -> AppUser: ...

    def update_user(self, user_id: int, *, role: Role | None = None, active: bool | None = None,
                    display_name: str | None = None) -> AppUser: ...

    def delete_user(self, user_id: int) -> None: ...

    def touch_login(self, user_id: int, at: datetime, display_name: str | None) -> None: ...

    def count_active(self, role: Role) -> int: ...

    def pending_request(self, email: str) -> AccessRequest | None: ...

    def add_request(self, email: str, display_name: str | None, note: str | None) -> AccessRequest: ...

    def get_request(self, request_id: int) -> AccessRequest | None: ...

    def list_requests(self, status: str | None = None, limit: int = 100) -> list[AccessRequest]: ...

    def decide_request(self, request_id: int, status: str, decided_by: str, at: datetime,
                       note: str | None = None) -> None: ...

    def audit(self, actor: str, action: str, target: str, detail: str | None = None) -> None: ...

    def list_audit(self, limit: int = 100) -> list[AuditEntry]: ...


@dataclass(frozen=True)
class Credential:
    """A person's password (only an scrypt hash) and sign-in state."""

    email: str
    password_hash: str
    must_change: bool
    failed_attempts: int = 0
    locked_until: datetime | None = None
    changed_at: datetime | None = None
    sessions_valid_after: datetime | None = None  # sessions opened before this are signed out
    seed_hash: str | None = None  # last ENGAGEIQ_ADMIN_PASSWORD_HASH applied (bootstrap admins)


class ICredentialRepository(Protocol):
    def get(self, email: str) -> Credential | None: ...

    def list_all(self) -> list[Credential]: ...

    def set_password(self, email: str, password_hash: str, *, must_change: bool, at: datetime) -> None:
        """Stores a new password, clears failures/lock and signs out sessions opened before ``at``."""

    def mark_seeded(self, email: str, seed_hash: str) -> None: ...

    def record_failure(self, email: str, at: datetime, *, lock_after: int, lock_until: datetime) -> Credential: ...

    def record_success(self, email: str) -> None: ...

    def delete(self, email: str) -> None: ...

    def add_attempt(self, email: str, client_ip: str | None, success: bool, at: datetime) -> None: ...

    def failures_since(self, client_ip: str, since: datetime) -> int: ...

    def purge_attempts(self, before: datetime) -> None: ...


class IPasswordHasher(Protocol):
    def hash(self, password: str) -> str: ...

    def verify(self, stored: str, password: str) -> bool: ...

    def is_hash(self, value: str) -> bool: ...
