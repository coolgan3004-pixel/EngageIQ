from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.domain.enums import IN_HAND_STATUSES, Priority, ProblemStatus
from app.domain.value_objects import Evidence


@dataclass(frozen=True)
class Detection:
    """A rule finding enriched with management policy (who, what to ask, by when)."""

    project_code: str
    rule_id: str
    rule_version: str
    subject: str
    priority: Priority
    category: str
    title: str
    detail: str
    evidence: tuple[Evidence, ...]
    contact: str
    recommended_action: str
    questions: tuple[str, ...]
    due_on: date
    metrics: Mapping[str, Any] = field(default_factory=dict)
    severity: float = 0.0
    track: str = "commitment"

    @property
    def fingerprint(self) -> str:
        return f"{self.project_code}:{self.rule_id}:{self.subject}"


@dataclass(frozen=True)
class ProblemEvent:
    on: date
    event_type: str
    from_status: ProblemStatus | None
    to_status: ProblemStatus
    note: str | None = None
    actor: str = "system"


class InvalidTransition(ValueError):
    pass


@dataclass
class Problem:
    """A management problem tracked across days. One per fingerprint, never duplicated."""

    fingerprint: str
    project_code: str
    rule_id: str
    rule_version: str
    subject: str
    priority: Priority
    category: str
    title: str
    detail: str
    evidence: tuple[Evidence, ...]
    contact: str
    recommended_action: str
    questions: tuple[str, ...]
    due_on: date
    first_detected_on: date
    last_detected_on: date
    status: ProblemStatus = ProblemStatus.OPEN
    metrics: Mapping[str, Any] = field(default_factory=dict)
    severity: float = 0.0
    priority_when_handled: Priority | None = None
    follow_up_on: date | None = None
    defer_until: date | None = None
    resolved_on: date | None = None
    last_note: str | None = None
    track: str = "commitment"
    id: int | None = None
    pending_events: list[ProblemEvent] = field(default_factory=list)

    @classmethod
    def from_detection(cls, detection: Detection, today: date) -> Problem:
        problem = cls(
            fingerprint=detection.fingerprint,
            project_code=detection.project_code,
            rule_id=detection.rule_id,
            rule_version=detection.rule_version,
            subject=detection.subject,
            priority=detection.priority,
            category=detection.category,
            title=detection.title,
            detail=detection.detail,
            evidence=detection.evidence,
            contact=detection.contact,
            recommended_action=detection.recommended_action,
            questions=detection.questions,
            due_on=detection.due_on,
            first_detected_on=today,
            last_detected_on=today,
            metrics=dict(detection.metrics),
            severity=detection.severity,
            track=detection.track,
        )
        problem.pending_events.append(
            ProblemEvent(today, "detected", None, ProblemStatus.OPEN, detection.title)
        )
        return problem

    @property
    def is_resolved(self) -> bool:
        return self.status is ProblemStatus.RESOLVED

    @property
    def worsened(self) -> bool:
        """True when the priority became more urgent after the manager last acted on it."""
        return (
            self.priority_when_handled is not None
            and self.priority < self.priority_when_handled
            and self.status is not ProblemStatus.OPEN
        )

    def follow_up_due(self, today: date) -> bool:
        return (
            self.status in IN_HAND_STATUSES
            and self.follow_up_on is not None
            and today >= self.follow_up_on
        )

    def needs_attention(self, today: date) -> bool:
        if self.status is ProblemStatus.RESOLVED:
            return False
        if self.status is ProblemStatus.OPEN:
            return True
        if self.worsened:
            return True
        if self.status is ProblemStatus.DEFERRED:
            return self.defer_until is None or today >= self.defer_until
        return self.follow_up_due(today)

    def apply_detection(self, detection: Detection, today: date) -> None:
        """Refresh facts from today's detection; reopen if it had been resolved."""
        previous_priority = self.priority
        self.rule_version = detection.rule_version
        self.priority = detection.priority
        self.category = detection.category
        self.title = detection.title
        self.detail = detection.detail
        self.evidence = detection.evidence
        self.contact = detection.contact
        self.recommended_action = detection.recommended_action
        self.questions = detection.questions
        self.metrics = dict(detection.metrics)
        self.severity = detection.severity
        self.track = detection.track
        self.last_detected_on = today
        if self.status is ProblemStatus.RESOLVED:
            self.pending_events.append(
                ProblemEvent(today, "redetected", self.status, ProblemStatus.OPEN, detection.title)
            )
            self.status = ProblemStatus.OPEN
            self.resolved_on = None
            self.priority_when_handled = None
            self.follow_up_on = None
            self.defer_until = None
            self.due_on = detection.due_on
        elif self.status is ProblemStatus.OPEN:
            self.due_on = detection.due_on
        if detection.priority < previous_priority:
            self.pending_events.append(
                ProblemEvent(
                    today,
                    "escalated_priority",
                    self.status,
                    self.status,
                    f"Priority {previous_priority.name} -> {detection.priority.name}",
                )
            )

    def auto_resolve(self, today: date) -> None:
        if self.status is ProblemStatus.RESOLVED:
            return
        self.pending_events.append(
            ProblemEvent(
                today,
                "auto_resolved",
                self.status,
                ProblemStatus.RESOLVED,
                "Condition no longer detected in the latest data",
            )
        )
        self.status = ProblemStatus.RESOLVED
        self.resolved_on = today

    def change_status(
        self,
        new_status: ProblemStatus,
        today: date,
        *,
        actor: str,
        note: str | None = None,
        follow_up_on: date | None = None,
        defer_until: date | None = None,
    ) -> None:
        if new_status is ProblemStatus.DEFERRED and not (note and note.strip()):
            raise InvalidTransition("Deferring requires a reason")
        if new_status is ProblemStatus.DEFERRED and defer_until is None:
            raise InvalidTransition("Deferring requires a date to resurface")
        if new_status is ProblemStatus.OPEN and self.status is ProblemStatus.RESOLVED:
            raise InvalidTransition("Resolved problems reopen automatically when re-detected")
        previous = self.status
        self.status = new_status
        self.last_note = note
        if new_status is ProblemStatus.RESOLVED:
            self.resolved_on = today
            self.follow_up_on = None
            self.defer_until = None
        elif new_status is ProblemStatus.DEFERRED:
            self.defer_until = defer_until
            self.follow_up_on = None
            self.priority_when_handled = self.priority
        elif new_status in IN_HAND_STATUSES:
            self.follow_up_on = follow_up_on
            self.defer_until = None
            self.priority_when_handled = self.priority
        else:
            self.priority_when_handled = None
            self.follow_up_on = None
            self.defer_until = None
        self.pending_events.append(
            ProblemEvent(today, "status_changed", previous, new_status, note, actor)
        )
