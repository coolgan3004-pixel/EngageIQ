from __future__ import annotations

from app.domain.enums import Priority, SourceKind, WorkState
from app.domain.rules.base import (
    Finding,
    Rule,
    RuleContext,
    RuleSettings,
    fmt_points,
    item_label,
)
from app.domain.scorecard import Track
from app.domain.value_objects import Evidence

_SPRINT_SOURCES = frozenset({SourceKind.JIRA, SourceKind.SPRINT_METRICS})
_OPEN_UNTESTED = frozenset(
    {WorkState.NOT_STARTED, WorkState.IN_PROGRESS, WorkState.IN_REVIEW, WorkState.UNKNOWN}
)


class SprintBurnBehindRule(Rule):
    rule_id = "R01"
    name = "Sprint burn behind plan"
    category = "Sprint delivery"
    description = (
        "Compares completed points (plus partial credit for items in testing) with a linear "
        "plan over the project's working days."
    )
    requires_any = _SPRINT_SOURCES

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        sprint = ctx.current_sprint
        total = ctx.sprint_total_working_days()
        if sprint is None or total == 0:
            return []
        items = ctx.committed_items()
        if not items:
            return []  # no story rows: progress cannot be measured (reported by the scorecard)
        committed = sprint.committed_points or sum(i.points or 0 for i in items)
        if committed <= 0:
            return []
        elapsed = ctx.sprint_elapsed_working_days()
        ratio = elapsed / total
        if ratio * 100 < settings.number("min_elapsed_pct", 30):
            return []
        done = sum(i.points or 0 for i in items if i.state is WorkState.DONE)
        testing = sum(i.points or 0 for i in items if i.state is WorkState.IN_TESTING)
        progress = done + testing * settings.number("testing_credit", 0.5)
        expected = committed * ratio
        gap_pct = (expected - progress) / committed * 100
        if gap_pct < settings.number("tolerance_pct", 20):
            return []
        remaining = ctx.sprint_remaining_working_days()
        critical = remaining <= settings.integer("critical_remaining_days", 2)
        return [
            Finding(
                subject=sprint.key,
                title=f"{sprint.name}: burn is {gap_pct:.0f}% behind plan",
                detail=(
                    f"{fmt_points(done)} pts done and {fmt_points(testing)} pts in testing of "
                    f"{fmt_points(committed)} committed. Plan expects ~{expected:.0f} by working "
                    f"day {elapsed} of {total}; {remaining} working day(s) left."
                ),
                evidence=(
                    Evidence(
                        sprint.source,
                        f"Committed {fmt_points(committed)} pts, done {fmt_points(done)} pts",
                        sprint.reference,
                        ctx.today,
                    ),
                ),
                metrics={
                    "sprint": sprint.name,
                    "gap_pct": round(gap_pct),
                    "done_points": done,
                    "committed_points": committed,
                    "remaining_days": remaining,
                },
                severity=gap_pct,
                priority=Priority.P1 if critical else None,
            )
        ]


class SprintEndingWithOpenWorkRule(Rule):
    rule_id = "R02"
    name = "Sprint ending with untested work"
    category = "Sprint delivery"
    description = "Near sprint end, committed items not yet in testing or done."
    requires_any = _SPRINT_SOURCES

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        sprint = ctx.current_sprint
        if sprint is None or sprint.end is None:
            return []
        remaining = ctx.sprint_remaining_working_days()
        if remaining > settings.integer("remaining_days_threshold", 2):
            return []
        open_items = [i for i in ctx.committed_items() if i.state in _OPEN_UNTESTED]
        if not open_items:
            return []
        points = sum(i.points or 0 for i in open_items)
        return [
            Finding(
                subject=sprint.key,
                title=(
                    f"{sprint.name} ends in {remaining} working day(s) with "
                    f"{len(open_items)} item(s) not yet in testing"
                ),
                detail=f"{fmt_points(points)} pts still in development: "
                + "; ".join(f"{item_label(i)} [{i.status}]" for i in open_items[:8]),
                evidence=tuple(
                    Evidence(i.source, f"{item_label(i)} is '{i.status}'", i.reference, ctx.today)
                    for i in open_items[:10]
                ),
                metrics={
                    "sprint": sprint.name,
                    "open_items": len(open_items),
                    "open_points": points,
                    "remaining_days": remaining,
                },
                severity=points,
            )
        ]


class ScopeCreepRule(Rule):
    rule_id = "R06"
    name = "Scope added after commitment"
    category = "Sprint scope"
    description = "Points introduced after sprint start beyond a share of the commitment."
    requires_any = _SPRINT_SOURCES

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        sprint = ctx.current_sprint
        if sprint is None:
            return []
        items = ctx.committed_items()
        added_items = [i for i in items if i.added_after_start]
        added = max(sum(i.points or 0 for i in added_items), sprint.scope_change_points or 0)
        committed = sprint.committed_points or sum(
            i.points or 0 for i in items if not i.added_after_start
        )
        if added <= 0 or committed <= 0:
            return []
        pct = added / committed * 100
        if pct < settings.number("threshold_pct", 15):
            return []
        evidence = [
            Evidence(i.source, f"{item_label(i)} added after sprint start", i.reference)
            for i in added_items[:10]
        ]
        if sprint.scope_change_points:
            note = f" ({sprint.scope_change_note})" if sprint.scope_change_note else ""
            evidence.append(
                Evidence(
                    sprint.source,
                    f"Sprint metrics record {fmt_points(sprint.scope_change_points)} pts "
                    f"introduced/removed{note}",
                    sprint.reference,
                )
            )
        return [
            Finding(
                subject=sprint.key,
                title=f"{sprint.name}: {pct:.0f}% scope added after commitment",
                detail=f"{fmt_points(added)} pts added against {fmt_points(committed)} pts committed.",
                evidence=tuple(evidence),
                metrics={"sprint": sprint.name, "added_points": added, "scope_pct": round(pct)},
                severity=pct,
            )
        ]


class StaleSprintDataRule(Rule):
    rule_id = "R13"
    name = "No current sprint data"
    category = "Data freshness"
    description = "No sprint in the metrics workbook covers today."
    requires_any = _SPRINT_SOURCES

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        if ctx.current_sprint is not None:
            return []
        if not ctx.calendar.is_working_day(ctx.today):
            return []
        dated = [s for s in ctx.sprints if s.end is not None]
        if not dated:
            return [
                Finding(
                    subject="no-sprints",
                    title="No sprint information found for this project",
                    detail="The sprint metrics workbook returned no sprint.",
                    evidence=(Evidence(SourceKind.SYSTEM, "0 sprints read", None, ctx.today),),
                    severity=1,
                )
            ]
        latest = max(dated, key=lambda s: s.end or ctx.today)
        assert latest.end is not None
        gap = ctx.calendar.working_days_after(latest.end, ctx.today)
        if gap < settings.integer("grace_working_days", 1):
            return []
        return [
            Finding(
                subject="no-current-sprint",
                title="Sprint data is not up to date - no sprint covers today",
                detail=(
                    f"Latest sprint on record is {latest.name} which ended on "
                    f"{latest.end:%d %b %Y} ({gap} working day(s) ago). Figures on this page "
                    f"cannot reflect the current sprint until the source is updated."
                ),
                evidence=(
                    Evidence(
                        latest.source,
                        f"Latest sprint: {latest.name} ({latest.start} to {latest.end})",
                        latest.reference,
                    ),
                ),
                metrics={"latest_sprint": latest.name, "working_days_since_end": gap},
                severity=gap,
            )
        ]


class MetricsAuditPendingRule(Rule):
    rule_id = "R14"
    track = Track.DELIVERY
    name = "Sprint metrics audit pending"
    category = "Governance"
    description = "The most recently closed sprint has no completed data-sanity audit."
    requires_any = frozenset({SourceKind.SPRINT_METRICS})

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        closed = [s for s in ctx.sprints if s.end is not None and s.end < ctx.today]
        if not closed:
            return []
        last = max(closed, key=lambda s: s.end or ctx.today)
        assert last.end is not None
        done_words = {w.lower() for w in settings.params.get("done_values", ["done", "completed"])}
        status = (last.audit_status or "").strip().lower()
        if status in done_words:
            return []
        age = ctx.calendar.working_days_after(last.end, ctx.today)
        if age < settings.integer("grace_working_days", 2):
            return []
        if age > settings.integer("max_age_working_days", 20):
            return []
        return [
            Finding(
                subject=last.key,
                title=f"{last.name}: data-sanity audit not recorded",
                detail=f"Sprint closed {age} working day(s) ago; audit status is "
                f"'{last.audit_status or 'blank'}'.",
                evidence=(
                    Evidence(last.source, "Audit status column is not completed", last.reference),
                ),
                metrics={"sprint": last.name, "age_days": age},
                severity=age,
            )
        ]
