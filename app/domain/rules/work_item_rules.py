from __future__ import annotations

from datetime import date

from app.domain.entities import StandupMeeting, StandupUpdate, WorkItem
from app.domain.enums import Priority, SourceKind, WorkState
from app.domain.rules.base import Finding, Rule, RuleContext, RuleSettings, item_label
from app.domain.value_objects import Evidence


def _person_key(update: StandupUpdate) -> str:
    return update.resource_key or update.person.strip().lower()


def _update_for(meeting: StandupMeeting, person_key: str) -> StandupUpdate | None:
    return next((u for u in meeting.updates if _person_key(u) == person_key), None)


class BlockedWorkRule(Rule):
    rule_id = "R03"
    name = "Blocked work"
    category = "Execution"
    description = (
        "Items marked blocked / on hold in the sprint workbook, or people reporting a blocker in "
        "consecutive standups, for at least N working days."
    )
    requires_any = frozenset({SourceKind.JIRA, SourceKind.MOM})

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        min_days = settings.integer("min_working_days", 2)
        findings = [*self._from_items(ctx, settings, min_days), *self._from_mom(ctx, min_days)]
        return findings

    def _from_items(
        self, ctx: RuleContext, settings: RuleSettings, min_days: int
    ) -> list[Finding]:
        findings: list[Finding] = []
        for item in ctx.current_items:
            if not item.is_blocked or not item.is_open:
                continue
            days: int | None = None
            if item.blocked_since is not None:
                days = ctx.calendar.count_working_days(item.blocked_since, ctx.today)
                if days < min_days:
                    continue
            elif not settings.flag("report_unknown_duration", True):
                continue
            duration = f"{days} working day(s)" if days is not None else "an unknown duration"
            findings.append(
                Finding(
                    subject=f"item:{item.item_id}",
                    title=f"{item_label(item)} blocked for {duration}",
                    detail=f"Reason: {item.blocked_reason or 'not recorded'}. "
                    f"Assignee: {', '.join(item.assignees) or 'unassigned'}.",
                    evidence=(
                        Evidence(
                            item.source,
                            f"Blocked since {item.blocked_since or 'unknown'}",
                            item.reference,
                            ctx.today,
                        ),
                    ),
                    metrics={
                        "item": item.item_id,
                        "days": days or 0,
                        "person": ", ".join(item.assignees),
                    },
                    severity=float(days or min_days),
                )
            )
        return findings

    def _from_mom(self, ctx: RuleContext, min_days: int) -> list[Finding]:
        latest = ctx.latest_standup_date()
        if latest is None:
            return []
        latest_meeting = ctx.standups_by_date()[latest]
        findings: list[Finding] = []
        for update in latest_meeting.updates:
            if update.blocker is None:
                continue
            key = _person_key(update)

            def has_blocker(meeting: StandupMeeting, key: str = key) -> bool:
                found = _update_for(meeting, key)
                return found is not None and found.blocker is not None

            streak = ctx.consecutive_standup_streak(has_blocker)
            if len(streak) < min_days:
                continue
            refs = ", ".join(f"#{r}" for r in update.item_refs) or "no item referenced"
            findings.append(
                Finding(
                    subject=f"mom:{key}",
                    title=f"{update.person} has reported a blocker for {len(streak)} "
                    "consecutive standups",
                    detail=f"Latest blocker: {update.blocker} ({refs}).",
                    evidence=tuple(
                        Evidence(
                            SourceKind.MOM,
                            f"{m.meeting_date:%d %b}: {(_update_for(m, key) or update).blocker}",
                            m.source_ref,
                            m.meeting_date,
                        )
                        for m in streak
                    ),
                    metrics={"person": update.person, "days": len(streak)},
                    severity=float(len(streak)),
                )
            )
        return findings


class StalledWorkRule(Rule):
    rule_id = "R04"
    name = "Stalled work"
    category = "Execution"
    description = "Items whose status has not changed for N working days."
    requires_any = frozenset({SourceKind.JIRA, SourceKind.SPRINT_METRICS})

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        if ctx.current_sprint is None:
            return []
        min_days = settings.integer("min_working_days", 3)
        include_not_started = settings.flag("include_not_started", False)
        findings: list[Finding] = []
        for item in ctx.current_items:
            if not item.is_open or item.is_blocked or item.status_since is None:
                continue
            if item.state is WorkState.NOT_STARTED and not include_not_started:
                continue
            idle = ctx.calendar.working_days_after(item.status_since, ctx.today)
            if idle < min_days:
                continue
            findings.append(
                Finding(
                    subject=f"item:{item.item_id}",
                    title=f"{item_label(item)} unchanged for {idle} working days",
                    detail=f"Status '{item.status}' since {item.status_since:%d %b %Y}. "
                    f"Assignee: {', '.join(item.assignees) or 'unassigned'}.",
                    evidence=(
                        Evidence(
                            item.source,
                            f"Status '{item.status}' first observed on {item.status_since}",
                            item.reference,
                            ctx.today,
                        ),
                    ),
                    metrics={
                        "item": item.item_id,
                        "days": idle,
                        "person": ", ".join(item.assignees),
                    },
                    severity=float(idle),
                )
            )
        return findings


class CarryoverRule(Rule):
    rule_id = "R05"
    name = "Story carried over across sprints"
    category = "Sprint delivery"
    description = (
        "Open items in the current sprint that were also left incomplete in the immediately "
        "preceding sprint(s). A completed membership (e.g. reopened work) resets the count."
    )
    requires_any = frozenset({SourceKind.JIRA, SourceKind.SPRINT_METRICS})

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        sprint = ctx.current_sprint
        if sprint is None or sprint.start is None:
            return []
        min_sprints = settings.integer("min_sprints", 2)
        critical = settings.integer("critical_sprints", 3)
        include_stretch = settings.flag("include_stretch", False)
        start: date = sprint.start
        # "<=": sprints often hand over on the same day (previous ends the day the next starts).
        prior_sprints = sorted(
            {
                (m.sprint_end, m.sprint_key)
                for m in ctx.memberships
                if m.sprint_end is not None and m.sprint_end <= start and m.sprint_key != sprint.key
            },
            reverse=True,
        )
        findings: list[Finding] = []
        for item in ctx.current_items:
            if not item.is_open or (item.is_stretch and not include_stretch):
                continue
            history = {
                m.sprint_key: m
                for m in ctx.memberships
                if m.item_id == item.item_id and (include_stretch or not m.is_stretch)
            }
            chain = []
            for _, key in prior_sprints:
                membership = history.get(key)
                if membership is None or membership.state is WorkState.DONE:
                    break
                chain.append(membership)
            total = 1 + len(chain)
            if total < min_sprints:
                continue
            names = [m.sprint_name for m in reversed(chain)] + [sprint.name]
            findings.append(
                Finding(
                    subject=f"item:{item.item_id}",
                    title=f"{item_label(item)} incomplete across {total} consecutive sprints",
                    detail=f"Sprints: {', '.join(names)}. Current status '{item.status}'. "
                    f"Assignee: {', '.join(item.assignees) or 'unassigned'}.",
                    evidence=tuple(
                        Evidence(
                            SourceKind.SPRINT_METRICS,
                            f"{m.sprint_name}: left in state '{m.state.value}'",
                            m.sprint_key,
                        )
                        for m in reversed(chain)
                    )
                    + (Evidence(item.source, f"{sprint.name}: '{item.status}'", item.reference),),
                    metrics={
                        "item": item.item_id,
                        "sprints": total,
                        "person": ", ".join(item.assignees),
                    },
                    severity=float(total),
                    priority=Priority.P1 if total >= critical else None,
                )
            )
        return findings


class UnassignedWorkRule(Rule):
    rule_id = "R07"
    name = "Committed work without an owner"
    category = "Execution"
    description = "Open committed items in the current sprint with no assignee."
    requires_any = frozenset({SourceKind.JIRA, SourceKind.SPRINT_METRICS})

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        sprint = ctx.current_sprint
        if sprint is None:
            return []
        items: list[WorkItem] = [
            i for i in ctx.committed_items() if i.is_open and not i.assignees
        ]
        if len(items) < settings.integer("min_items", 1):
            return []
        return [
            Finding(
                subject=sprint.key,
                title=f"{sprint.name}: {len(items)} committed item(s) have no owner",
                detail="; ".join(item_label(i) for i in items[:8]),
                evidence=tuple(
                    Evidence(i.source, f"{item_label(i)} has no assignee", i.reference)
                    for i in items[:10]
                ),
                metrics={"sprint": sprint.name, "count": len(items)},
                severity=float(len(items)),
            )
        ]
