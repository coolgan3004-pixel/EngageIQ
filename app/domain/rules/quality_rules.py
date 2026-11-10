from __future__ import annotations

from app.domain.enums import Priority, SourceKind
from app.domain.rules.base import Finding, Rule, RuleContext, RuleSettings, item_label
from app.domain.scorecard import Track
from app.domain.value_objects import Evidence


class DefectPressureRule(Rule):
    rule_id = "R10"
    track = Track.DELIVERY
    name = "Defect pressure"
    category = "Quality"
    description = "Open defects in the current sprint above a threshold, or any open client-found defect."
    requires_any = frozenset({SourceKind.JIRA, SourceKind.SPRINT_METRICS})

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        sprint = ctx.current_sprint
        if sprint is None:
            return []
        open_defects = [d for d in ctx.defects() if d.is_open]
        findings: list[Finding] = []
        external = [d for d in open_defects if d.is_external]
        if external:
            findings.append(
                Finding(
                    subject=f"{sprint.key}:external",
                    title=f"{len(external)} client-reported defect(s) open in {sprint.name}",
                    detail="; ".join(
                        f"{item_label(d)} [{d.priority or 'no priority'}, {d.status}]"
                        for d in external[:6]
                    ),
                    evidence=tuple(
                        Evidence(d.source, f"{item_label(d)} - {d.status}", d.reference)
                        for d in external[:10]
                    ),
                    metrics={"count": len(external), "sprint": sprint.name},
                    severity=float(len(external)),
                    priority=settings.priority_param("external_priority", Priority.P2),
                )
            )
        if len(open_defects) > settings.integer("max_open_defects", 3):
            findings.append(
                Finding(
                    subject=f"{sprint.key}:volume",
                    title=f"{len(open_defects)} open defects in {sprint.name}",
                    detail="; ".join(item_label(d) for d in open_defects[:8]),
                    evidence=tuple(
                        Evidence(d.source, f"{item_label(d)} - {d.status}", d.reference)
                        for d in open_defects[:10]
                    ),
                    metrics={"count": len(open_defects), "sprint": sprint.name},
                    severity=float(len(open_defects)),
                )
            )
        return findings
