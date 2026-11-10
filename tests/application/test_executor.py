from __future__ import annotations

from datetime import date
from typing import ClassVar

from app.application.dto import RuleDefinition
from app.application.risk_engine.executor import DISABLED, ERROR, PARTIAL, RAN, SKIPPED, RuleExecutor
from app.domain.enums import Priority, SourceKind
from app.domain.rules.base import Finding, Rule, RuleContext, RulePolicy, RuleSettings
from tests.builders import ctx


class _Finds(Rule):
    rule_id = "X1"
    name = "finds"
    category = "Test"
    description = "always finds"
    requires_any: ClassVar[frozenset[SourceKind]] = frozenset({SourceKind.MOM})

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        return [Finding("s", "Raj is away", "d", (), {"person": "Raj", "days": 3.0})]


class _Escalates(_Finds):
    rule_id = "X2"

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        return [Finding("s", "urgent", "d", (), {}, priority=Priority.P1)]


class _Boom(_Finds):
    rule_id = "X3"

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        raise RuntimeError("bug")


class _NeedsJira(_Finds):
    rule_id = "X4"
    requires_any = frozenset({SourceKind.JIRA})


def _definition(rule_id: str, *, enabled: bool = True, contact: str = "tech_lead", respond: int = 2) -> RuleDefinition:
    return RuleDefinition(
        RuleSettings(rule_id, enabled, Priority.P2, "2.1"),
        RulePolicy(contact, "Call {contact} about {person} ({days} days)", ("Why {person}?",), respond),
    )


def test_executor_isolates_failures_and_reports_status() -> None:
    executor = RuleExecutor([_Finds(), _Escalates(), _Boom(), _NeedsJira()])
    definitions = {r: _definition(r) for r in ("X1", "X2", "X3", "X4")}
    result = executor.run(ctx(date(2025, 3, 5), sources=[SourceKind.MOM]), definitions)
    statuses = {e.rule_id: e.status for e in result.executions}
    assert statuses == {"X1": RAN, "X2": RAN, "X3": ERROR, "X4": SKIPPED}
    assert result.fully_evaluated_rule_ids == {"X1", "X2"}


def test_policy_templates_contact_and_due_date() -> None:
    executor = RuleExecutor([_Finds(), _Escalates()])
    definitions = {"X1": _definition("X1", contact="assignee"), "X2": _definition("X2")}
    result = executor.run(ctx(date(2025, 3, 7), sources=[SourceKind.MOM]), definitions)
    by_rule = {d.rule_id: d for d in result.detections}
    assert by_rule["X1"].contact == "Raj"
    assert by_rule["X1"].recommended_action == "Call Raj about Raj (3 days)"
    assert by_rule["X1"].questions == ("Why Raj?",)
    assert by_rule["X1"].due_on == date(2025, 3, 11)  # Fri + 2 working days
    assert by_rule["X2"].priority is Priority.P1
    assert by_rule["X2"].due_on == date(2025, 3, 7)  # P1 always due today
    assert by_rule["X2"].contact == "Tech Lead - Tom"
    assert result.detections[0].rule_id == "X2"  # sorted by priority


def test_disabled_and_failed_sources() -> None:
    executor = RuleExecutor([_Finds()])
    disabled = executor.run(ctx(date(2025, 3, 5)), {"X1": _definition("X1", enabled=False)})
    assert disabled.executions[0].status == DISABLED and not disabled.detections
    partial = executor.run(
        ctx(date(2025, 3, 5), sources=[SourceKind.MOM]), {"X1": _definition("X1")},
        failed_sources=frozenset({SourceKind.MOM}),
    )
    assert partial.executions[0].status == PARTIAL
    assert "X1" not in partial.fully_evaluated_rule_ids


def test_duplicate_rule_ids_rejected() -> None:
    try:
        RuleExecutor([_Finds(), _Finds()])
    except ValueError:
        return
    raise AssertionError("expected ValueError")
