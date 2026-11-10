from __future__ import annotations

from datetime import date

import pytest

from app.domain.enums import Priority, ProblemStatus, SourceKind
from app.domain.problem import Detection, InvalidTransition, Problem
from app.domain.value_objects import Evidence

D1 = date(2025, 3, 3)
D2 = date(2025, 3, 4)


def detection(priority: Priority = Priority.P2, subject: str = "item:1") -> Detection:
    return Detection(
        project_code="TST", rule_id="R05", rule_version="1.0", subject=subject, priority=priority,
        category="Sprint delivery", title="carryover", detail="d",
        evidence=(Evidence(SourceKind.SPRINT_METRICS, "x"),), contact="Tech Lead",
        recommended_action="talk", questions=("why?",), due_on=D1,
    )


def test_new_problem_needs_attention_and_records_event() -> None:
    p = Problem.from_detection(detection(), D1)
    assert p.fingerprint == "TST:R05:item:1"
    assert p.needs_attention(D1)
    assert p.pending_events[0].event_type == "detected"


def test_acknowledged_problem_hidden_until_follow_up() -> None:
    p = Problem.from_detection(detection(), D1)
    p.change_status(ProblemStatus.CONTACTED, D1, actor="em", follow_up_on=D2)
    assert not p.needs_attention(D1)
    assert p.needs_attention(D2)
    assert p.follow_up_due(D2)


def test_redetection_does_not_reset_manager_status() -> None:
    p = Problem.from_detection(detection(), D1)
    p.change_status(ProblemStatus.ACKNOWLEDGED, D1, actor="em", follow_up_on=date(2025, 3, 10))
    p.apply_detection(detection(), D2)
    assert p.status is ProblemStatus.ACKNOWLEDGED
    assert not p.needs_attention(D2)


def test_priority_escalation_resurfaces_handled_problem() -> None:
    p = Problem.from_detection(detection(Priority.P2), D1)
    p.change_status(ProblemStatus.ACKNOWLEDGED, D1, actor="em", follow_up_on=date(2025, 3, 10))
    p.apply_detection(detection(Priority.P1), D2)
    assert p.worsened
    assert p.needs_attention(D2)
    assert any(e.event_type == "escalated_priority" for e in p.pending_events)


def test_defer_requires_reason_and_date() -> None:
    p = Problem.from_detection(detection(), D1)
    with pytest.raises(InvalidTransition):
        p.change_status(ProblemStatus.DEFERRED, D1, actor="em", defer_until=D2)
    with pytest.raises(InvalidTransition):
        p.change_status(ProblemStatus.DEFERRED, D1, actor="em", note="client holiday")
    p.change_status(ProblemStatus.DEFERRED, D1, actor="em", note="client holiday", defer_until=D2)
    assert not p.needs_attention(D1)
    assert p.needs_attention(D2)


def test_auto_resolve_then_reopen_on_redetection() -> None:
    p = Problem.from_detection(detection(), D1)
    p.change_status(ProblemStatus.CONTACTED, D1, actor="em", follow_up_on=D2)
    p.auto_resolve(D2)
    assert p.is_resolved and p.resolved_on == D2
    p.apply_detection(detection(), date(2025, 3, 5))
    assert p.status is ProblemStatus.OPEN
    assert p.follow_up_on is None
    assert [e.event_type for e in p.pending_events][-1] == "redetected"
