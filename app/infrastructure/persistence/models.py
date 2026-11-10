from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


# ---------------------------------------------------------------- project configuration
class ProjectRow(Timestamped, Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    account: Mapped[str] = mapped_column(String(100))
    business_priority: Mapped[int] = mapped_column(Integer, default=2)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    contacts_json: Mapped[str] = mapped_column(Text, default="{}")
    sources_json: Mapped[str] = mapped_column(Text, default="{}")


class ResourceRow(Timestamped, Base):
    __tablename__ = "resources"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(80), unique=True)
    display_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(200))


class ProjectResourceRow(Timestamped, Base):
    """Historical assignment of a global resource to a project (closed, never deleted)."""

    __tablename__ = "project_resources"
    __table_args__ = (
        UniqueConstraint("project_id", "resource_id", "active_from"),
        Index("ix_project_resources_active", "project_id", "active_to"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    resource_id: Mapped[int] = mapped_column(ForeignKey("resources.id"))
    role: Mapped[str | None] = mapped_column(String(80))
    allocation_pct: Mapped[int] = mapped_column(Integer, default=100)
    aliases_json: Mapped[str] = mapped_column(Text, default="[]")
    active_from: Mapped[date] = mapped_column(Date)
    active_to: Mapped[date | None] = mapped_column(Date)


class ProjectCalendarRow(Timestamped, Base):
    __tablename__ = "project_calendars"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), unique=True)
    working_weekdays: Mapped[str] = mapped_column(String(20))
    holidays_json: Mapped[str] = mapped_column(Text, default="[]")


# ---------------------------------------------------------------- sync / audit
class SyncRunRow(Base):
    __tablename__ = "sync_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_date: Mapped[date] = mapped_column(Date, index=True)
    trigger: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="running")
    message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SourceStatusRow(Base):
    __tablename__ = "source_statuses"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("sync_runs.id"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    kind: Mapped[str] = mapped_column(String(30))
    state: Mapped[str] = mapped_column(String(30))
    message: Mapped[str] = mapped_column(Text)
    detail: Mapped[str | None] = mapped_column(Text)


class RuleExecutionRow(Base):
    __tablename__ = "rule_executions"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("sync_runs.id"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    rule_id: Mapped[str] = mapped_column(String(20), index=True)
    rule_version: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))
    findings: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str | None] = mapped_column(Text)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SourceDocumentRow(Base):
    """Every source file version seen (path + hash). Prevents duplicate processing."""

    __tablename__ = "source_documents"
    __table_args__ = (
        UniqueConstraint("project_id", "path", "sha256"),
        Index("ix_source_documents_hash", "project_id", "sha256"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    kind: Mapped[str] = mapped_column(String(30))
    path: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(128))
    size: Mapped[int] = mapped_column(Integer)
    modified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20))
    processed_by: Mapped[str | None] = mapped_column(String(80))
    error: Mapped[str | None] = mapped_column(Text)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


# ---------------------------------------------------------------- sprint and story
class SprintRow(Base):
    __tablename__ = "sprints"
    __table_args__ = (UniqueConstraint("project_id", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    key: Mapped[str] = mapped_column(String(120))
    name: Mapped[str] = mapped_column(String(200))
    start: Mapped[date | None] = mapped_column(Date)
    end: Mapped[date | None] = mapped_column(Date)
    original_committed_points: Mapped[float | None] = mapped_column(Float)
    committed_points: Mapped[float | None] = mapped_column(Float)
    completed_points: Mapped[float | None] = mapped_column(Float)
    scope_change_points: Mapped[float | None] = mapped_column(Float)
    scope_change_note: Mapped[str | None] = mapped_column(Text)
    remarks: Mapped[str | None] = mapped_column(Text)
    audit_status: Mapped[str | None] = mapped_column(String(100))
    stats_json: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(30))
    reference: Mapped[str | None] = mapped_column(Text)
    first_seen_on: Mapped[date] = mapped_column(Date)
    last_seen_on: Mapped[date] = mapped_column(Date)


class SprintSnapshotRow(Base):
    __tablename__ = "sprint_snapshots"
    __table_args__ = (UniqueConstraint("sprint_id", "snapshot_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    sprint_id: Mapped[int] = mapped_column(ForeignKey("sprints.id"))
    snapshot_date: Mapped[date] = mapped_column(Date)
    day_number: Mapped[int] = mapped_column(Integer)
    total_days: Mapped[int] = mapped_column(Integer)
    remaining_days: Mapped[int] = mapped_column(Integer)
    committed_points: Mapped[float] = mapped_column(Float)
    done_points: Mapped[float] = mapped_column(Float)
    testing_points: Mapped[float] = mapped_column(Float)
    open_items: Mapped[int] = mapped_column(Integer)


class WorkItemRow(Base):
    __tablename__ = "work_items"
    __table_args__ = (UniqueConstraint("project_id", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    external_id: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(Text, default="")
    item_type: Mapped[str] = mapped_column(String(20), default="story")
    status: Mapped[str] = mapped_column(String(100), default="unknown")
    state: Mapped[str] = mapped_column(String(20), default="unknown")
    points: Mapped[float | None] = mapped_column(Float)
    assignees_json: Mapped[str] = mapped_column(Text, default="[]")
    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    blocked_reason: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str | None] = mapped_column(String(40))
    is_external: Mapped[bool | None] = mapped_column(Boolean)
    is_stretch: Mapped[bool] = mapped_column(Boolean, default=False)
    crc_comments: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    pr_created: Mapped[date | None] = mapped_column(Date)
    pr_approved: Mapped[date | None] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(30), default="sprint_metrics")
    reference: Mapped[str | None] = mapped_column(Text)
    first_seen_on: Mapped[date] = mapped_column(Date)
    last_seen_on: Mapped[date] = mapped_column(Date)


class WorkItemStatusRow(Base):
    """Append-only: a row is added only when the observed status changes."""

    __tablename__ = "work_item_status_history"
    __table_args__ = (Index("ix_status_history_item", "work_item_id", "observed_on"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    work_item_id: Mapped[int] = mapped_column(ForeignKey("work_items.id"))
    status: Mapped[str] = mapped_column(String(100))
    state: Mapped[str] = mapped_column(String(20))
    observed_on: Mapped[date] = mapped_column(Date)


class WorkItemSprintRow(Base):
    """Story movement across sprints, with the state last observed in each sprint."""

    __tablename__ = "work_item_sprint_history"
    __table_args__ = (UniqueConstraint("work_item_id", "sprint_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    work_item_id: Mapped[int] = mapped_column(ForeignKey("work_items.id"))
    sprint_key: Mapped[str] = mapped_column(String(120), index=True)
    sprint_name: Mapped[str] = mapped_column(String(200))
    sprint_end: Mapped[date | None] = mapped_column(Date)
    state: Mapped[str] = mapped_column(String(20))
    is_stretch: Mapped[bool] = mapped_column(Boolean, default=False)
    first_seen_on: Mapped[date] = mapped_column(Date)
    last_seen_on: Mapped[date] = mapped_column(Date)


# ---------------------------------------------------------------- standup
class StandupMeetingRow(Base):
    __tablename__ = "standup_meetings"
    __table_args__ = (
        UniqueConstraint("project_id", "source_ref"),
        Index("ix_standup_project_date", "project_id", "meeting_date"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    meeting_date: Mapped[date] = mapped_column(Date)
    source_document_id: Mapped[int | None] = mapped_column(ForeignKey("source_documents.id"))
    source_ref: Mapped[str] = mapped_column(Text)
    conducted: Mapped[bool | None] = mapped_column(Boolean)
    confidence: Mapped[float] = mapped_column(Float)
    extractor: Mapped[str] = mapped_column(String(80), default="rules", server_default="rules")
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")
    decisions_json: Mapped[str] = mapped_column(Text, default="[]")
    statements_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    attendance: Mapped[list[AttendanceRow]] = relationship(
        cascade="all, delete-orphan", lazy="selectin"
    )
    updates: Mapped[list[StandupUpdateRow]] = relationship(
        cascade="all, delete-orphan", lazy="selectin"
    )


class AttendanceRow(Base):
    __tablename__ = "attendance_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    meeting_id: Mapped[int] = mapped_column(ForeignKey("standup_meetings.id"), index=True)
    resource_id: Mapped[int | None] = mapped_column(ForeignKey("resources.id"), index=True)
    resource_key: Mapped[str | None] = mapped_column(String(80))
    person: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text)


class StandupUpdateRow(Base):
    __tablename__ = "standup_updates"
    id: Mapped[int] = mapped_column(primary_key=True)
    meeting_id: Mapped[int] = mapped_column(ForeignKey("standup_meetings.id"), index=True)
    resource_id: Mapped[int | None] = mapped_column(ForeignKey("resources.id"))
    resource_key: Mapped[str | None] = mapped_column(String(80))
    person: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    blocker: Mapped[str | None] = mapped_column(Text)
    item_refs_json: Mapped[str] = mapped_column(Text, default="[]")


class ActionItemRow(Base):
    __tablename__ = "action_items"
    __table_args__ = (UniqueConstraint("project_id", "fingerprint"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    fingerprint: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    owner: Mapped[str | None] = mapped_column(String(200))
    owner_key: Mapped[str | None] = mapped_column(String(80))
    due: Mapped[date | None] = mapped_column(Date)
    is_closed: Mapped[bool] = mapped_column(Boolean, default=False)
    raised_on: Mapped[date] = mapped_column(Date)
    last_seen_on: Mapped[date] = mapped_column(Date)
    source_ref: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------- intelligence
class ProblemRow(Timestamped, Base):
    __tablename__ = "problems"
    __table_args__ = (Index("ix_problems_project_status", "project_id", "status"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(400), unique=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    rule_id: Mapped[str] = mapped_column(String(20))
    rule_version: Mapped[str] = mapped_column(String(20))
    subject: Mapped[str] = mapped_column(String(300))
    priority: Mapped[int] = mapped_column(Integer)
    category: Mapped[str] = mapped_column(String(80))
    track: Mapped[str] = mapped_column(String(20), default="commitment", server_default="commitment")
    title: Mapped[str] = mapped_column(Text)
    detail: Mapped[str] = mapped_column(Text)
    evidence_json: Mapped[str] = mapped_column(Text)
    contact: Mapped[str] = mapped_column(String(200))
    recommended_action: Mapped[str] = mapped_column(Text)
    questions_json: Mapped[str] = mapped_column(Text)
    metrics_json: Mapped[str] = mapped_column(Text, default="{}")
    severity: Mapped[float] = mapped_column(Float, default=0)
    due_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20))
    priority_when_handled: Mapped[int | None] = mapped_column(Integer)
    follow_up_on: Mapped[date | None] = mapped_column(Date)
    defer_until: Mapped[date | None] = mapped_column(Date)
    resolved_on: Mapped[date | None] = mapped_column(Date, index=True)
    last_note: Mapped[str | None] = mapped_column(Text)
    first_detected_on: Mapped[date] = mapped_column(Date)
    last_detected_on: Mapped[date] = mapped_column(Date)


class ProblemEventRow(Base):
    """Management action history: detections, manager responses, auto-resolutions."""

    __tablename__ = "problem_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    problem_id: Mapped[int] = mapped_column(ForeignKey("problems.id"), index=True)
    on: Mapped[date] = mapped_column(Date)
    event_type: Mapped[str] = mapped_column(String(40))
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProjectHealthSnapshotRow(Base):
    __tablename__ = "project_health_snapshots"
    __table_args__ = (UniqueConstraint("project_id", "snapshot_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    snapshot_date: Mapped[date] = mapped_column(Date)
    health: Mapped[str] = mapped_column(String(20))
    counts_json: Mapped[str] = mapped_column(Text)
    reasons_json: Mapped[str] = mapped_column(Text)
    summary_json: Mapped[str] = mapped_column(Text)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- access control
class AppUserRow(Base):
    """People an admin has given access to (they sign in with e-mail + password)."""

    __tablename__ = "app_users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str | None] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(String(254))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AccessRequestRow(Base):
    __tablename__ = "access_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), index=True)
    display_name: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_by: Mapped[str | None] = mapped_column(String(254))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)


class AccessAuditRow(Base):
    """Every access change (who granted/changed/removed what, and when). Append-only."""

    __tablename__ = "access_audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(254))
    action: Mapped[str] = mapped_column(String(40))
    target: Mapped[str] = mapped_column(String(254))
    detail: Mapped[str | None] = mapped_column(Text)


class UserCredentialRow(Base):
    """Passwords (scrypt hashes only) and sign-in state, for bootstrap admins and added users."""

    __tablename__ = "user_credentials"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    must_change: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sessions_valid_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    seed_hash: Mapped[str | None] = mapped_column(String(255))


class LoginAttemptRow(Base):
    """Recent sign-in attempts, for per-network throttling (purged after a day)."""

    __tablename__ = "login_attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    email: Mapped[str] = mapped_column(String(254))
    client_ip: Mapped[str | None] = mapped_column(String(64), index=True)
    success: Mapped[bool] = mapped_column(Boolean, default=False)
