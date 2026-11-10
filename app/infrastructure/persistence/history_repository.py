from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.application.dto import ProjectSources, ProjectSummary, SourceFile, SprintProgress
from app.domain.entities import (
    ActionItem,
    AttendanceEntry,
    MeetingStatement,
    Sprint,
    SprintMembership,
    StandupMeeting,
    StandupUpdate,
    WorkItem,
)
from app.domain.enums import (
    AttendanceStatus,
    SourceKind,
    WorkItemType,
    WorkState,
)
from app.infrastructure.persistence.models import (
    ActionItemRow,
    AttendanceRow,
    ProjectCalendarRow,
    ProjectHealthSnapshotRow,
    ProjectResourceRow,
    ProjectRow,
    ResourceRow,
    SourceDocumentRow,
    SprintRow,
    SprintSnapshotRow,
    StandupMeetingRow,
    StandupUpdateRow,
    WorkItemRow,
    WorkItemSprintRow,
    WorkItemStatusRow,
)
from app.infrastructure.persistence.serializers import (
    dumps,
    sprint_stats_from_json,
    sprint_stats_to_json,
    summary_from_json,
    summary_to_json,
)


class UnknownProjectError(LookupError):
    pass


def project_id(session: Session, code: str) -> int:
    pid = session.scalar(select(ProjectRow.id).where(ProjectRow.code == code))
    if pid is None:
        raise UnknownProjectError(code)
    return pid


class SqlHistoryRepository:
    """Implements IHistoryRepository. History is appended or refreshed, never rewritten."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    # ------------------------------------------------------------ project configuration
    def upsert_project(self, sources: ProjectSources, today: date, *, sync_team: bool = True) -> None:
        project = sources.project
        with self._sessions.begin() as s:
            row = s.scalar(select(ProjectRow).where(ProjectRow.code == project.code))
            if row is None:
                row = ProjectRow(code=project.code)
                s.add(row)
            row.name = project.name
            row.account = project.account
            row.business_priority = project.business_priority
            row.timezone = project.timezone
            row.contacts_json = dumps(dict(project.contacts))
            row.sources_json = dumps(
                {
                    "sprint_metrics": sources.metrics.path if sources.metrics else None,
                    "mom": sources.mom.folder if sources.mom else None,
                }
            )
            s.flush()
            calendar = s.scalar(select(ProjectCalendarRow).where(ProjectCalendarRow.project_id == row.id))
            if calendar is None:
                calendar = ProjectCalendarRow(project_id=row.id)
                s.add(calendar)
            calendar.working_weekdays = ",".join(str(d) for d in sorted(project.calendar.working_weekdays))
            calendar.holidays_json = dumps(sorted(project.calendar.holidays))
            if sync_team:
                self._sync_assignments(s, row.id, sources, today)

    @staticmethod
    def _sync_assignments(s: Session, pid: int, sources: ProjectSources, today: date) -> None:
        active = {
            a.resource_id: a
            for a in s.scalars(
                select(ProjectResourceRow).where(
                    ProjectResourceRow.project_id == pid, ProjectResourceRow.active_to.is_(None)
                )
            )
        }
        configured: set[int] = set()
        for resource in sources.project.resources:
            res = s.scalar(select(ResourceRow).where(ResourceRow.key == resource.key))
            if res is None:
                res = ResourceRow(key=resource.key, display_name=resource.display_name)
                s.add(res)
            res.display_name = resource.display_name
            res.email = resource.email
            s.flush()
            configured.add(res.id)
            aliases = dumps(list(resource.aliases))
            current = active.get(res.id)
            if current is not None:
                unchanged = (
                    current.role == resource.role
                    and current.allocation_pct == resource.allocation_pct
                    and current.aliases_json == aliases
                )
                if unchanged:
                    continue
                if current.active_from == today:
                    current.role, current.allocation_pct, current.aliases_json = (
                        resource.role, resource.allocation_pct, aliases
                    )
                    continue
                current.active_to = today
            same_day = s.scalar(
                select(ProjectResourceRow).where(
                    ProjectResourceRow.project_id == pid,
                    ProjectResourceRow.resource_id == res.id,
                    ProjectResourceRow.active_from == today,
                )
            )
            if same_day is not None:  # closed earlier today and back again: reopen, don't duplicate
                same_day.active_to = None
                same_day.role, same_day.allocation_pct, same_day.aliases_json = (
                    resource.role, resource.allocation_pct, aliases
                )
                continue
            s.add(
                ProjectResourceRow(
                    project_id=pid,
                    resource_id=res.id,
                    role=resource.role,
                    allocation_pct=resource.allocation_pct,
                    aliases_json=aliases,
                    active_from=today,
                )
            )
        for resource_id, assignment in active.items():
            if resource_id not in configured:
                assignment.active_to = today

    # ------------------------------------------------------------ source documents
    def is_document_processed(
        self, project_code: str, file: SourceFile, processor: str | None = None
    ) -> bool:
        with self._sessions() as s:
            pid = project_id(s, project_code)
            row = s.execute(
                select(SourceDocumentRow.status, SourceDocumentRow.processed_by).where(
                    SourceDocumentRow.project_id == pid,
                    SourceDocumentRow.path == file.path,
                    SourceDocumentRow.sha256 == file.sha256,
                )
            ).first()
            if row is None or row[0] not in ("processed", "skipped"):
                return False
            return processor is None or row[0] == "skipped" or row[1] == processor

    def record_document(
        self, project_code: str, kind: str, file: SourceFile, status: str, error: str | None = None
    ) -> None:
        with self._sessions.begin() as s:
            self._upsert_document(s, project_id(s, project_code), kind, file, status, error)

    @staticmethod
    def _upsert_document(
        s: Session, pid: int, kind: str, file: SourceFile, status: str, error: str | None,
        processed_by: str | None = None,
    ) -> SourceDocumentRow:
        row = s.scalar(
            select(SourceDocumentRow).where(
                SourceDocumentRow.project_id == pid,
                SourceDocumentRow.path == file.path,
                SourceDocumentRow.sha256 == file.sha256,
            )
        )
        if row is None:
            row = SourceDocumentRow(
                project_id=pid, kind=kind, path=file.path, name=file.name, sha256=file.sha256,
                size=file.size, modified_at=file.modified_at, status=status,
            )
            s.add(row)
        row.status = status
        row.error = error
        row.processed_by = processed_by
        s.flush()
        return row

    # ------------------------------------------------------------ standups
    def save_standup(self, project_code: str, file: SourceFile, meeting: StandupMeeting) -> None:
        with self._sessions.begin() as s:
            pid = project_id(s, project_code)
            doc = self._upsert_document(s, pid, "mom", file, "processed", None, meeting.extractor)
            existing = s.scalar(
                select(StandupMeetingRow).where(
                    StandupMeetingRow.project_id == pid,
                    StandupMeetingRow.source_ref == meeting.source_ref,
                )
            )
            if existing is not None:
                s.delete(existing)
                s.flush()
            resource_ids = {key: rid for key, rid in s.execute(select(ResourceRow.key, ResourceRow.id))}
            row = StandupMeetingRow(
                project_id=pid,
                meeting_date=meeting.meeting_date,
                source_document_id=doc.id,
                source_ref=meeting.source_ref,
                conducted=meeting.conducted,
                confidence=meeting.confidence,
                extractor=meeting.extractor,
                warnings_json=dumps(list(meeting.warnings)),
                decisions_json=dumps(list(meeting.decisions)),
                statements_json=dumps(
                    [
                        {"text": st.text, "person": st.person, "resource_key": st.resource_key,
                         "item_refs": list(st.item_refs)}
                        for st in meeting.statements
                    ]
                ),
            )
            row.attendance = [
                AttendanceRow(
                    resource_id=resource_ids.get(a.resource_key or ""),
                    resource_key=a.resource_key,
                    person=a.person,
                    status=a.status.value,
                    note=a.note,
                )
                for a in meeting.attendance
            ]
            row.updates = [
                StandupUpdateRow(
                    resource_id=resource_ids.get(u.resource_key or ""),
                    resource_key=u.resource_key,
                    person=u.person,
                    text=u.text,
                    blocker=u.blocker,
                    item_refs_json=dumps(list(u.item_refs)),
                )
                for u in meeting.updates
            ]
            s.add(row)
            for action in meeting.action_items:
                self._upsert_action(s, pid, action, meeting.meeting_date)

    @staticmethod
    def _upsert_action(s: Session, pid: int, action: ActionItem, seen_on: date) -> None:
        row = s.scalar(
            select(ActionItemRow).where(
                ActionItemRow.project_id == pid, ActionItemRow.fingerprint == action.fingerprint
            )
        )
        if row is None:
            s.add(
                ActionItemRow(
                    project_id=pid, fingerprint=action.fingerprint, text=action.text,
                    owner=action.owner, owner_key=action.owner_key, due=action.due,
                    is_closed=action.is_closed, raised_on=action.raised_on, last_seen_on=seen_on,
                    source_ref=action.source_ref,
                )
            )
            return
        row.raised_on = min(row.raised_on, action.raised_on)
        if seen_on >= row.last_seen_on:
            row.last_seen_on = seen_on
            row.is_closed = action.is_closed
            row.due = action.due or row.due
            row.source_ref = action.source_ref

    def load_standups(self, project_code: str, since: date) -> list[StandupMeeting]:
        with self._sessions() as s:
            pid = project_id(s, project_code)
            rows = s.scalars(
                select(StandupMeetingRow)
                .where(StandupMeetingRow.project_id == pid, StandupMeetingRow.meeting_date >= since)
                .order_by(StandupMeetingRow.meeting_date, StandupMeetingRow.processed_at)
            ).all()
            by_date: dict[date, StandupMeeting] = {}
            for row in rows:
                by_date[row.meeting_date] = StandupMeeting(
                    meeting_date=row.meeting_date,
                    source_ref=row.source_ref,
                    conducted=row.conducted,
                    attendance=tuple(
                        AttendanceEntry(a.person, a.resource_key, AttendanceStatus(a.status), a.note)
                        for a in row.attendance
                    ),
                    updates=tuple(
                        StandupUpdate(
                            u.person, u.resource_key, u.text, u.blocker,
                            tuple(json.loads(u.item_refs_json or "[]")),
                        )
                        for u in row.updates
                    ),
                    decisions=tuple(json.loads(row.decisions_json or "[]")),
                    statements=tuple(
                        MeetingStatement(
                            text=st["text"], person=st.get("person"),
                            resource_key=st.get("resource_key"),
                            item_refs=tuple(st.get("item_refs", [])),
                        )
                        for st in json.loads(row.statements_json or "[]")
                    ),
                    confidence=row.confidence,
                    warnings=tuple(json.loads(row.warnings_json or "[]")),
                    extractor=row.extractor or "rules",
                )
            return list(by_date.values())

    def load_action_items(self, project_code: str) -> list[ActionItem]:
        with self._sessions() as s:
            pid = project_id(s, project_code)
            return [
                ActionItem(
                    text=r.text, raised_on=r.raised_on, owner=r.owner, owner_key=r.owner_key,
                    due=r.due, is_closed=r.is_closed, source_ref=r.source_ref,
                )
                for r in s.scalars(select(ActionItemRow).where(ActionItemRow.project_id == pid))
            ]

    # ------------------------------------------------------------ sprints and items
    def save_sprints(self, project_code: str, sprints: Iterable[Sprint], today: date) -> None:
        with self._sessions.begin() as s:
            pid = project_id(s, project_code)
            existing = {r.key: r for r in s.scalars(select(SprintRow).where(SprintRow.project_id == pid))}
            for sprint in sprints:
                row = existing.get(sprint.key)
                if row is None:
                    row = SprintRow(project_id=pid, key=sprint.key, first_seen_on=today, source=sprint.source.value)
                    s.add(row)
                if row.original_committed_points is None:
                    row.original_committed_points = sprint.committed_points
                row.name = sprint.name
                row.start = sprint.start
                row.end = sprint.end
                row.committed_points = sprint.committed_points
                row.completed_points = sprint.completed_points
                row.scope_change_points = sprint.scope_change_points
                row.scope_change_note = sprint.scope_change_note
                row.remarks = sprint.remarks
                row.audit_status = sprint.audit_status
                if sprint.quality is not None or sprint.unplanned_leave_days or sprint.planned_leave_days is not None:
                    row.stats_json = sprint_stats_to_json(
                        sprint.quality, sprint.unplanned_leave_days, sprint.planned_leave_days
                    )
                row.source = sprint.source.value
                row.reference = sprint.reference
                row.last_seen_on = today

    def observe_work_items(
        self, project_code: str, items: Iterable[WorkItem], today: date
    ) -> dict[str, date]:
        since: dict[str, date] = {}
        with self._sessions.begin() as s:
            pid = project_id(s, project_code)
            existing = {
                r.external_id: r
                for r in s.scalars(select(WorkItemRow).where(WorkItemRow.project_id == pid))
            }
            for item in items:
                row = existing.get(item.item_id)
                if row is None:
                    row = WorkItemRow(project_id=pid, external_id=item.item_id, first_seen_on=today)
                    s.add(row)
                    existing[item.item_id] = row
                row.title = item.title or row.title
                row.item_type = item.item_type.value
                row.status = item.status
                row.state = item.state.value
                row.points = item.points
                row.assignees_json = dumps(list(item.assignees))
                row.is_blocked = item.is_blocked
                row.blocked_reason = item.blocked_reason
                row.priority = item.priority
                row.is_external = item.is_external
                row.is_stretch = item.is_stretch
                row.crc_comments = item.crc_comments
                row.pr_created = item.pr_created
                row.pr_approved = item.pr_approved
                row.source = item.source.value
                row.reference = item.reference
                row.last_seen_on = today
                s.flush()
                last = s.scalar(
                    select(WorkItemStatusRow)
                    .where(WorkItemStatusRow.work_item_id == row.id)
                    .order_by(WorkItemStatusRow.observed_on.desc(), WorkItemStatusRow.id.desc())
                    .limit(1)
                )
                if last is None or last.status != item.status:
                    observed = item.status_since or today
                    s.add(WorkItemStatusRow(work_item_id=row.id, status=item.status,
                                            state=item.state.value, observed_on=observed))
                    since[item.item_id] = observed
                else:
                    since[item.item_id] = last.observed_on
        return since

    def save_memberships(
        self, project_code: str, memberships: Iterable[SprintMembership], today: date
    ) -> None:
        with self._sessions.begin() as s:
            pid = project_id(s, project_code)
            items = {
                r.external_id: r
                for r in s.scalars(select(WorkItemRow).where(WorkItemRow.project_id == pid))
            }
            existing = {
                (r.work_item_id, r.sprint_key): r
                for r in s.scalars(
                    select(WorkItemSprintRow).join(WorkItemRow).where(WorkItemRow.project_id == pid)
                )
            }
            for m in memberships:
                item = items.get(m.item_id)
                if item is None:
                    item = WorkItemRow(
                        project_id=pid, external_id=m.item_id, state=m.state.value,
                        first_seen_on=today, last_seen_on=today,
                    )
                    s.add(item)
                    s.flush()
                    items[m.item_id] = item
                row = existing.get((item.id, m.sprint_key))
                if row is None:
                    row = WorkItemSprintRow(
                        work_item_id=item.id, sprint_key=m.sprint_key, first_seen_on=today
                    )
                    s.add(row)
                    existing[(item.id, m.sprint_key)] = row
                row.sprint_name = m.sprint_name
                row.sprint_end = m.sprint_end
                row.state = m.state.value
                row.is_stretch = m.is_stretch
                row.last_seen_on = today

    def load_memberships(self, project_code: str) -> list[SprintMembership]:
        with self._sessions() as s:
            pid = project_id(s, project_code)
            rows = s.execute(
                select(WorkItemRow.external_id, WorkItemSprintRow)
                .join(WorkItemSprintRow, WorkItemSprintRow.work_item_id == WorkItemRow.id)
                .where(WorkItemRow.project_id == pid)
            ).all()
            return [
                SprintMembership(
                    item_id=external_id,
                    sprint_key=m.sprint_key,
                    sprint_name=m.sprint_name,
                    sprint_end=m.sprint_end,
                    state=WorkState(m.state),
                    is_stretch=m.is_stretch,
                )
                for external_id, m in rows
            ]

    def save_sprint_snapshot(self, project_code: str, progress: SprintProgress, today: date) -> None:
        with self._sessions.begin() as s:
            pid = project_id(s, project_code)
            sprint_id = s.scalar(
                select(SprintRow.id).where(SprintRow.project_id == pid, SprintRow.key == progress.key)
            )
            if sprint_id is None:
                return
            row = s.scalar(
                select(SprintSnapshotRow).where(
                    SprintSnapshotRow.sprint_id == sprint_id, SprintSnapshotRow.snapshot_date == today
                )
            )
            if row is None:
                row = SprintSnapshotRow(sprint_id=sprint_id, snapshot_date=today)
                s.add(row)
            row.day_number = progress.day_number
            row.total_days = progress.total_days
            row.remaining_days = progress.remaining_days
            row.committed_points = progress.committed_points
            row.done_points = progress.done_points
            row.testing_points = progress.testing_points
            row.open_items = progress.open_items

    def save_summary(self, summary: ProjectSummary) -> None:
        with self._sessions.begin() as s:
            pid = project_id(s, summary.code)
            row = s.scalar(
                select(ProjectHealthSnapshotRow).where(
                    ProjectHealthSnapshotRow.project_id == pid,
                    ProjectHealthSnapshotRow.snapshot_date == summary.as_of,
                )
            )
            if row is None:
                row = ProjectHealthSnapshotRow(project_id=pid, snapshot_date=summary.as_of)
                s.add(row)
            row.health = summary.health.value
            row.counts_json = dumps(dict(summary.counts))
            row.reasons_json = dumps(list(summary.health_reasons))
            row.summary_json = summary_to_json(summary)
            row.synced_at = summary.synced_at

    def latest_summaries(self) -> list[ProjectSummary]:
        with self._sessions() as s:
            latest: dict[int, ProjectHealthSnapshotRow] = {}
            for row in s.scalars(
                select(ProjectHealthSnapshotRow).order_by(
                    ProjectHealthSnapshotRow.synced_at, ProjectHealthSnapshotRow.id
                )
            ):
                latest[row.project_id] = row
            return [summary_from_json(r.summary_json) for r in latest.values()]

    def health_history(self, project_code: str) -> list[tuple[date, str, dict[str, int]]]:
        with self._sessions() as s:
            pid = project_id(s, project_code)
            rows = s.scalars(
                select(ProjectHealthSnapshotRow)
                .where(ProjectHealthSnapshotRow.project_id == pid)
                .order_by(ProjectHealthSnapshotRow.snapshot_date)
            )
            return [(r.snapshot_date, r.health, json.loads(r.counts_json)) for r in rows]

    def resource_names(self, project_code: str) -> dict[str, str]:
        """Display name per resource key for the project's current team (for showing assignees)."""
        with self._sessions() as s:
            pid = project_id(s, project_code)
            rows = s.execute(
                select(ResourceRow.key, ResourceRow.display_name)
                .join(ProjectResourceRow, ProjectResourceRow.resource_id == ResourceRow.id)
                .where(ProjectResourceRow.project_id == pid, ProjectResourceRow.active_to.is_(None))
            ).all()
            return {key: name for key, name in rows if name}

    def sprint_items(self, project_code: str, sprint_key: str) -> list[WorkItem]:
        with self._sessions() as s:
            pid = project_id(s, project_code)
            rows = s.execute(
                select(WorkItemRow, WorkItemSprintRow)
                .join(WorkItemSprintRow, WorkItemSprintRow.work_item_id == WorkItemRow.id)
                .where(WorkItemRow.project_id == pid, WorkItemSprintRow.sprint_key == sprint_key)
            ).all()
            return [
                WorkItem(
                    item_id=item.external_id,
                    title=item.title,
                    item_type=WorkItemType(item.item_type),
                    status=item.status,
                    state=WorkState(m.state),
                    sprint_key=sprint_key,
                    points=item.points,
                    assignees=tuple(json.loads(item.assignees_json or "[]")),
                    is_stretch=m.is_stretch,
                    is_blocked=item.is_blocked,
                    blocked_reason=item.blocked_reason,
                    priority=item.priority,
                    is_external=item.is_external,
                    crc_comments=item.crc_comments or 0,
                    pr_created=item.pr_created,
                    pr_approved=item.pr_approved,
                    source=SourceKind(item.source),
                    reference=item.reference,
                )
                for item, m in rows
            ]

    def item_sprint_counts(self, project_code: str) -> dict[str, int]:
        counts: dict[str, int] = defaultdict(int)
        for m in self.load_memberships(project_code):
            if not m.is_stretch:
                counts[m.item_id] += 1
        return dict(counts)

    def sprint_history(self, project_code: str) -> list[Sprint]:
        with self._sessions() as s:
            pid = project_id(s, project_code)
            rows = s.scalars(
                select(SprintRow).where(SprintRow.project_id == pid).order_by(SprintRow.start)
            )
            result: list[Sprint] = []
            for r in rows:
                quality, unplanned, planned = sprint_stats_from_json(r.stats_json)
                result.append(
                    Sprint(
                        key=r.key, name=r.name, start=r.start, end=r.end,
                        committed_points=r.committed_points, completed_points=r.completed_points,
                        scope_change_points=r.scope_change_points, scope_change_note=r.scope_change_note,
                        remarks=r.remarks, audit_status=r.audit_status, source=SourceKind(r.source),
                        reference=r.reference, quality=quality, unplanned_leave_days=unplanned,
                        planned_leave_days=planned,
                    )
                )
            return result

    def health_trend(self, project_code: str, limit: int = 60) -> list[tuple[date, ProjectSummary]]:
        with self._sessions() as s:
            pid = project_id(s, project_code)
            rows = s.scalars(
                select(ProjectHealthSnapshotRow)
                .where(ProjectHealthSnapshotRow.project_id == pid)
                .order_by(ProjectHealthSnapshotRow.snapshot_date.desc())
                .limit(limit)
            ).all()
            return [(r.snapshot_date, summary_from_json(r.summary_json)) for r in reversed(rows)]

    def portfolio_trend(self, days: int = 30) -> list[tuple[date, str, str, float | None]]:
        """(date, project code, health, score) for all projects - feeds the portfolio trend chart."""
        with self._sessions() as s:
            codes = {pid: code for pid, code in s.execute(select(ProjectRow.id, ProjectRow.code))}
            rows = s.scalars(
                select(ProjectHealthSnapshotRow).order_by(ProjectHealthSnapshotRow.snapshot_date)
            ).all()
            dates = sorted({r.snapshot_date for r in rows})[-days:]
            keep = set(dates)
            result: list[tuple[date, str, str, float | None]] = []
            for r in rows:
                if r.snapshot_date in keep:
                    summary = summary_from_json(r.summary_json)
                    result.append((r.snapshot_date, codes.get(r.project_id, "?"), r.health, summary.health_score))
            return result
