from __future__ import annotations

from datetime import date

from app.domain.entities import MeetingRisk, StandupMeeting
from app.domain.enums import Priority, RiskCategory, RiskSeverity, SourceKind
from app.domain.rules.base import Finding, Rule, RuleContext, RuleSettings, item_label
from app.domain.rules.signals import SignalCatalog, SignalMatch, item_key
from app.domain.scorecard import Track
from app.domain.value_objects import Evidence

_SEVERITY_RANK = {RiskSeverity.LOW: 1, RiskSeverity.MEDIUM: 2, RiskSeverity.HIGH: 3}
_DEFAULT_PRIORITY = {"high": "P2", "medium": "P3", "low": "P4"}


class StandupRiskRule(Rule):
    rule_id = "R16"
    name = "Risk raised in standup"
    category = "Delivery risk"
    description = (
        "Risk statements in the latest standup MOM - e.g. client not responding, waiting for "
        "clarification, no access, delays - found by the configurable phrase catalogue in "
        "rules.yaml. Each alert quotes the exact sentence. Priority follows severity and "
        "escalates when the same risk recurs on consecutive standups."
    )
    requires_any = frozenset({SourceKind.MOM})

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        latest_day = ctx.latest_standup_date()
        if latest_day is None:
            return []
        staleness = settings.integer("max_staleness_working_days", 2)
        if ctx.calendar.working_days_after(latest_day, ctx.today) > staleness:
            return []
        catalog = SignalCatalog.from_params(settings.params)
        cache: dict[date, list[MeetingRisk]] = {}

        def risks_of(meeting: StandupMeeting) -> list[MeetingRisk]:
            if meeting.meeting_date not in cache:
                cache[meeting.meeting_date] = catalog.risks(meeting)
            return cache[meeting.meeting_date]

        latest = ctx.standups_by_date()[latest_day]
        mapping = {**_DEFAULT_PRIORITY, **dict(settings.params.get("severity_priority", {}))}
        min_severity = RiskSeverity(str(settings.params.get("min_severity", "medium")))
        escalate_after = settings.integer("escalate_after_meetings", 3)
        grouped: dict[str, list[MeetingRisk]] = {}
        for risk in risks_of(latest):
            if _SEVERITY_RANK[risk.severity] >= _SEVERITY_RANK[min_severity]:
                grouped.setdefault(risk.anchor, []).append(risk)
        findings: list[Finding] = []
        for anchor, risks in grouped.items():

            def mentioned(meeting: StandupMeeting, anchor: str = anchor) -> bool:
                return any(r.anchor == anchor for r in risks_of(meeting))

            streak = ctx.consecutive_standup_streak(mentioned)
            worst = max(risks, key=lambda r: _SEVERITY_RANK[r.severity])
            priority = Priority.parse(mapping[worst.severity.value])
            if len(streak) >= escalate_after and priority > Priority.P1:
                priority = Priority(priority - 1)
            refs = sorted({ref for r in risks for ref in r.item_refs})
            owner = worst.owner or ""
            days = f" (raised in {len(streak)} consecutive standups)" if len(streak) > 1 else ""
            findings.append(
                Finding(
                    subject=f"mom-risk:{anchor}",
                    title=f"{worst.summary}{days}",
                    detail=(
                        f"Category: {worst.category.value.replace('_', ' ')} · severity "
                        f"{worst.severity.value}"
                        + (f" · items {', '.join('#' + r for r in refs)}" if refs else "")
                        + (f" · raised by/for {owner}" if owner else "")
                    ),
                    evidence=tuple(
                        Evidence(SourceKind.MOM, f'"{r.quote}"', m.source_ref, m.meeting_date)
                        for m in streak
                        for r in [x for x in risks_of(m) if x.anchor == anchor][:1]
                    ),
                    metrics={
                        "person": owner,
                        "days": len(streak),
                        "item": refs[0] if refs else "",
                        "category": worst.category.value,
                    },
                    severity=float(_SEVERITY_RANK[worst.severity] * 10 + len(streak)),
                    priority=priority,
                    track=Track.DELIVERY if worst.category is RiskCategory.QUALITY else None,
                )
            )
        return findings


class StuckItemInStandupRule(Rule):
    rule_id = "R17"
    name = "Work item repeatedly waiting or blocked in standups"
    category = "Execution"
    description = (
        "A story/defect that appears in a waiting / blocked / under-review / clarification "
        "sentence in at least N of the last M standup MOMs. Missing MOM days are skipped, not "
        "counted. Escalates to P1 when the item is open in a sprint that is about to end."
    )
    requires_any = frozenset({SourceKind.MOM})

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        latest_day = ctx.latest_standup_date()
        if latest_day is None:
            return []
        if ctx.calendar.working_days_after(latest_day, ctx.today) > settings.integer(
            "max_staleness_working_days", 2
        ):
            return []
        catalog = SignalCatalog.from_params(settings.params)
        window = settings.integer("window_meetings", 4)
        needed = settings.integer("min_meetings", 3)
        meetings = sorted(
            (m for m in ctx.standups if m.meeting_date <= ctx.today),
            key=lambda m: m.meeting_date,
            reverse=True,
        )[:window]
        hits: dict[str, list[tuple[StandupMeeting, SignalMatch]]] = {}
        for meeting in meetings:
            seen: set[str] = set()
            for match in catalog.matches(meeting):
                for ref in match.statement.item_refs:
                    key = item_key(ref)
                    if key not in seen:
                        seen.add(key)
                        hits.setdefault(key, []).append((meeting, match))
        latest_items = {key for key, rows in hits.items() if rows[0][0].meeting_date == latest_day}
        open_items = {item_key(i.item_id): i for i in ctx.current_items if i.is_open}
        remaining = ctx.sprint_remaining_working_days() if ctx.current_sprint else None
        critical_days = settings.integer("critical_remaining_days", 1)
        findings: list[Finding] = []
        for key in sorted(latest_items):
            rows = hits[key]
            if len(rows) < needed:
                continue
            item = open_items.get(key)
            label = item_label(item) if item else f"#{key}"
            kinds = " → ".join(dict.fromkeys(m.definition.label.lower() for _, m in reversed(rows)))
            people = sorted({m.statement.person for _, m in rows if m.statement.person})
            urgent = item is not None and remaining is not None and remaining <= critical_days
            sprint_note = ""
            if item is not None and ctx.current_sprint is not None:
                sprint_note = (
                    f" It is '{item.status}' in {ctx.current_sprint.name}, which ends in "
                    f"{remaining} working day(s)."
                )
            findings.append(
                Finding(
                    subject=f"item:{key}",
                    title=f"{label} reported as waiting/blocked in {len(rows)} of the last "
                    f"{len(meetings)} standups",
                    detail=f"Pattern: {kinds}. Mentioned by {', '.join(people) or 'the team'}.{sprint_note}",
                    evidence=tuple(
                        Evidence(SourceKind.MOM, f'"{m.statement.text}"', mt.source_ref, mt.meeting_date)
                        for mt, m in rows
                    ),
                    metrics={"item": key, "days": len(rows), "person": people[0] if people else ""},
                    severity=float(len(rows) + (10 if urgent else 0)),
                    priority=Priority.P1 if urgent else None,
                )
            )
        return findings
