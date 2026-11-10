from __future__ import annotations

import logging
import string
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.application.dto import RuleDefinition
from app.domain.enums import Priority, SourceKind
from app.domain.problem import Detection
from app.domain.rules.base import Finding, Rule, RuleContext, RulePolicy

logger = logging.getLogger(__name__)

RAN = "ran"
PARTIAL = "partial"
SKIPPED = "skipped"
DISABLED = "disabled"
ERROR = "error"


@dataclass(frozen=True)
class RuleExecutionRecord:
    rule_id: str
    rule_version: str
    status: str
    findings: int = 0
    message: str | None = None


@dataclass(frozen=True)
class RuleRunResult:
    detections: tuple[Detection, ...]
    executions: tuple[RuleExecutionRecord, ...]

    @property
    def fully_evaluated_rule_ids(self) -> frozenset[str]:
        """Rules that ran with all their configured sources; safe for auto-resolution."""
        return frozenset(e.rule_id for e in self.executions if e.status in (RAN, DISABLED))


class _SafeDict(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _render(template: str, values: Mapping[str, Any]) -> str:
    return string.Formatter().vformat(template, (), _SafeDict(values))


def _display(value: Any) -> Any:
    if isinstance(value, float):
        return f"{round(value, 1):g}"
    return value


class RuleExecutor:
    def __init__(self, rules: Sequence[Rule]) -> None:
        ids = [r.rule_id for r in rules]
        if len(ids) != len(set(ids)):
            raise ValueError(f"Duplicate rule ids: {ids}")
        self._rules = list(rules)

    @property
    def rules(self) -> list[Rule]:
        return list(self._rules)

    def run(
        self,
        ctx: RuleContext,
        definitions: Mapping[str, RuleDefinition],
        *,
        failed_sources: frozenset[SourceKind] = frozenset(),
    ) -> RuleRunResult:
        detections: list[Detection] = []
        records: list[RuleExecutionRecord] = []
        for rule in self._rules:
            definition = definitions.get(rule.rule_id)
            if definition is None or not definition.settings.enabled:
                version = definition.settings.version if definition else "-"
                records.append(RuleExecutionRecord(rule.rule_id, version, DISABLED))
                continue
            version = definition.settings.version
            if not rule.can_run(ctx):
                needed = ", ".join(sorted(s.value for s in rule.requires_any))
                records.append(
                    RuleExecutionRecord(rule.rule_id, version, SKIPPED, 0, f"needs one of: {needed}")
                )
                continue
            try:
                findings = rule.evaluate(ctx, definition.settings)
            except Exception as exc:  # one faulty rule must not stop the others
                logger.exception("Rule %s failed for %s", rule.rule_id, ctx.project.code)
                records.append(RuleExecutionRecord(rule.rule_id, version, ERROR, 0, str(exc)))
                continue
            detections.extend(self._enrich(rule, ctx, definition, f) for f in findings)
            degraded = rule.requires_any & failed_sources
            status = PARTIAL if degraded else RAN
            message = (
                f"sources failed: {', '.join(sorted(s.value for s in degraded))}"
                if degraded
                else None
            )
            records.append(RuleExecutionRecord(rule.rule_id, version, status, len(findings), message))
        detections.sort(key=lambda d: (d.priority, -d.severity))
        return RuleRunResult(tuple(detections), tuple(records))

    @staticmethod
    def _enrich(
        rule: Rule, ctx: RuleContext, definition: RuleDefinition, finding: Finding
    ) -> Detection:
        policy: RulePolicy = definition.policy
        priority = finding.priority or definition.settings.priority
        person = str(finding.metrics.get("person") or "").strip()
        if policy.contact_role in ("assignee", "owner") and person:
            contact = person
        elif policy.contact_role in ("assignee", "owner"):
            contact = ctx.project.contact_label("tech_lead")
        else:
            contact = ctx.project.contact_label(policy.contact_role)
        values: dict[str, Any] = {
            **{k: _display(v) for k, v in finding.metrics.items()},
            "contact": contact,
            "project": ctx.project.name,
            "title": finding.title,
        }
        respond_in = 0 if priority is Priority.P1 else policy.respond_within_working_days
        return Detection(
            project_code=ctx.project.code,
            rule_id=rule.rule_id,
            rule_version=definition.settings.version,
            subject=finding.subject,
            priority=priority,
            category=rule.category,
            title=finding.title,
            detail=finding.detail,
            evidence=finding.evidence,
            contact=contact,
            recommended_action=_render(policy.action, values),
            questions=tuple(_render(q, values) for q in policy.questions),
            due_on=ctx.calendar.add_working_days(ctx.today, respond_in),
            metrics=dict(finding.metrics),
            severity=finding.severity,
            track=(finding.track or rule.track).value,
        )
