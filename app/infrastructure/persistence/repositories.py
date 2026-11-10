from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.application.dto import SourceStatus
from app.application.risk_engine.executor import RuleExecutionRecord
from app.domain.enums import Priority, ProblemStatus
from app.domain.problem import Problem, ProblemEvent
from app.infrastructure.persistence.history_repository import project_id
from app.infrastructure.persistence.models import (
    ProblemEventRow,
    ProblemRow,
    ProjectRow,
    RuleExecutionRow,
    SourceStatusRow,
    SyncRunRow,
)
from app.infrastructure.persistence.serializers import dumps, evidence_from_json, evidence_to_json


class SqlProblemRepository:
    """Implements IProblemRepository; every state change is journaled in problem_events."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    @staticmethod
    def _codes(s: Session) -> dict[int, str]:
        return {pid: code for pid, code in s.execute(select(ProjectRow.id, ProjectRow.code))}

    @staticmethod
    def _to_domain(row: ProblemRow, code: str) -> Problem:
        return Problem(
            id=row.id,
            fingerprint=row.fingerprint,
            project_code=code,
            rule_id=row.rule_id,
            rule_version=row.rule_version,
            subject=row.subject,
            priority=Priority(row.priority),
            category=row.category,
            track=row.track or "commitment",
            title=row.title,
            detail=row.detail,
            evidence=evidence_from_json(row.evidence_json),
            contact=row.contact,
            recommended_action=row.recommended_action,
            questions=tuple(json.loads(row.questions_json or "[]")),
            due_on=row.due_on,
            first_detected_on=row.first_detected_on,
            last_detected_on=row.last_detected_on,
            status=ProblemStatus(row.status),
            metrics=json.loads(row.metrics_json or "{}"),
            severity=row.severity,
            priority_when_handled=Priority(row.priority_when_handled) if row.priority_when_handled else None,
            follow_up_on=row.follow_up_on,
            defer_until=row.defer_until,
            resolved_on=row.resolved_on,
            last_note=row.last_note,
        )

    def get(self, problem_id: int) -> Problem | None:
        with self._sessions() as s:
            row = s.get(ProblemRow, problem_id)
            return None if row is None else self._to_domain(row, self._codes(s)[row.project_id])

    def get_by_fingerprints(self, fingerprints: Iterable[str]) -> dict[str, Problem]:
        keys = list(fingerprints)
        if not keys:
            return {}
        with self._sessions() as s:
            codes = self._codes(s)
            rows = s.scalars(select(ProblemRow).where(ProblemRow.fingerprint.in_(keys)))
            return {r.fingerprint: self._to_domain(r, codes[r.project_id]) for r in rows}

    def list_unresolved(self, project_code: str | None = None) -> list[Problem]:
        with self._sessions() as s:
            codes = self._codes(s)
            query = select(ProblemRow).where(ProblemRow.status != ProblemStatus.RESOLVED.value)
            if project_code is not None:
                query = query.where(ProblemRow.project_id == project_id(s, project_code))
            return [self._to_domain(r, codes[r.project_id]) for r in s.scalars(query)]

    def list_resolved_since(self, since: date) -> list[Problem]:
        with self._sessions() as s:
            codes = self._codes(s)
            rows = s.scalars(
                select(ProblemRow).where(
                    ProblemRow.status == ProblemStatus.RESOLVED.value, ProblemRow.resolved_on >= since
                )
            )
            return [self._to_domain(r, codes[r.project_id]) for r in rows]

    def save(self, problem: Problem) -> Problem:
        with self._sessions.begin() as s:
            row: ProblemRow | None = None
            if problem.id is not None:
                row = s.get(ProblemRow, problem.id)
            if row is None:
                row = s.scalar(select(ProblemRow).where(ProblemRow.fingerprint == problem.fingerprint))
            if row is None:
                row = ProblemRow(fingerprint=problem.fingerprint, project_id=project_id(s, problem.project_code))
                s.add(row)
            row.rule_id = problem.rule_id
            row.rule_version = problem.rule_version
            row.subject = problem.subject
            row.priority = int(problem.priority)
            row.category = problem.category
            row.track = problem.track
            row.title = problem.title
            row.detail = problem.detail
            row.evidence_json = evidence_to_json(problem.evidence)
            row.contact = problem.contact
            row.recommended_action = problem.recommended_action
            row.questions_json = dumps(list(problem.questions))
            row.metrics_json = dumps(dict(problem.metrics))
            row.severity = problem.severity
            row.due_on = problem.due_on
            row.status = problem.status.value
            row.priority_when_handled = int(problem.priority_when_handled) if problem.priority_when_handled else None
            row.follow_up_on = problem.follow_up_on
            row.defer_until = problem.defer_until
            row.resolved_on = problem.resolved_on
            row.last_note = problem.last_note
            row.first_detected_on = problem.first_detected_on
            row.last_detected_on = problem.last_detected_on
            s.flush()
            for event in problem.pending_events:
                s.add(
                    ProblemEventRow(
                        problem_id=row.id,
                        on=event.on,
                        event_type=event.event_type,
                        from_status=event.from_status.value if event.from_status else None,
                        to_status=event.to_status.value,
                        note=event.note,
                        actor=event.actor,
                    )
                )
            problem.pending_events.clear()
            problem.id = row.id
        return problem

    def events(self, problem_id: int) -> list[ProblemEvent]:
        with self._sessions() as s:
            rows = s.scalars(
                select(ProblemEventRow)
                .where(ProblemEventRow.problem_id == problem_id)
                .order_by(ProblemEventRow.id)
            )
            return [
                ProblemEvent(
                    on=r.on,
                    event_type=r.event_type,
                    from_status=ProblemStatus(r.from_status) if r.from_status else None,
                    to_status=ProblemStatus(r.to_status),
                    note=r.note,
                    actor=r.actor,
                )
                for r in rows
            ]


class SqlSyncRunRepository:
    """Implements ISyncRunRepository: run, per-source and per-rule audit trail."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def start(self, run_date: date, trigger: str, started_at: datetime) -> int:
        with self._sessions.begin() as s:
            row = SyncRunRow(run_date=run_date, trigger=trigger, started_at=started_at)
            s.add(row)
            s.flush()
            return row.id

    def finish(self, run_id: int, status: str, finished_at: datetime, message: str) -> None:
        with self._sessions.begin() as s:
            row = s.get(SyncRunRow, run_id)
            if row is not None:
                row.status = status
                row.finished_at = finished_at
                row.message = message

    def record_source_statuses(
        self, run_id: int, project_code: str, statuses: Sequence[SourceStatus]
    ) -> None:
        with self._sessions.begin() as s:
            pid = project_id(s, project_code)
            for st in statuses:
                s.add(
                    SourceStatusRow(
                        run_id=run_id, project_id=pid, kind=st.kind.value, state=st.state.value,
                        message=st.message, detail=st.detail,
                    )
                )

    def record_rule_executions(
        self, run_id: int, project_code: str, records: Sequence[RuleExecutionRecord]
    ) -> None:
        with self._sessions.begin() as s:
            pid = project_id(s, project_code)
            for r in records:
                s.add(
                    RuleExecutionRow(
                        run_id=run_id, project_id=pid, rule_id=r.rule_id, rule_version=r.rule_version,
                        status=r.status, findings=r.findings, message=r.message,
                    )
                )

    def last_finished_at(self) -> datetime | None:
        with self._sessions() as s:
            return s.scalar(
                select(SyncRunRow.finished_at)
                .where(SyncRunRow.finished_at.is_not(None))
                .order_by(SyncRunRow.finished_at.desc())
                .limit(1)
            )

    def recent_runs(self, limit: int = 20) -> list[dict[str, object]]:
        with self._sessions() as s:
            rows = s.scalars(select(SyncRunRow).order_by(SyncRunRow.id.desc()).limit(limit))
            return [
                {
                    "id": r.id, "run_date": r.run_date, "trigger": r.trigger, "status": r.status,
                    "started_at": r.started_at, "finished_at": r.finished_at, "message": r.message,
                }
                for r in rows
            ]

    def rule_executions(self, limit: int = 200) -> list[dict[str, object]]:
        with self._sessions() as s:
            codes = {pid: code for pid, code in s.execute(select(ProjectRow.id, ProjectRow.code))}
            rows = s.scalars(select(RuleExecutionRow).order_by(RuleExecutionRow.id.desc()).limit(limit))
            return [
                {
                    "run": r.run_id, "project": codes.get(r.project_id), "rule": r.rule_id,
                    "version": r.rule_version, "status": r.status, "findings": r.findings,
                    "message": r.message, "at": r.executed_at,
                }
                for r in rows
            ]
