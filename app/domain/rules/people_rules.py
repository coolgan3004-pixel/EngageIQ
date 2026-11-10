from __future__ import annotations

from collections import defaultdict

from app.domain.entities import Resource, StandupMeeting
from app.domain.enums import AttendanceStatus, Priority, SourceKind
from app.domain.rules.base import Finding, Rule, RuleContext, RuleSettings, fmt_points
from app.domain.scorecard import Track
from app.domain.value_objects import Evidence

_AWAY = frozenset({AttendanceStatus.ABSENT, AttendanceStatus.ON_LEAVE})


def _open_points_by_person(ctx: RuleContext) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for item in ctx.committed_items():
        if not item.is_open or not item.assignees:
            continue
        share = (item.points or 0) / len(item.assignees)
        for person in item.assignees:
            totals[person] += share
    return totals


class ResourceAbsenceRule(Rule):
    rule_id = "R08"
    track = Track.RESOURCE
    name = "Resource away for consecutive working days"
    category = "People"
    description = (
        "Explicitly recorded absence/leave in consecutive standups. A person not mentioned is "
        "never treated as absent; a working day with no MOM breaks the streak."
    )
    requires_any = frozenset({SourceKind.MOM})

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        threshold = settings.integer("consecutive_days", 3)
        include_leave = settings.flag("include_planned_leave", True)
        leave_priority = settings.priority_param("leave_priority", Priority.P3)
        away = _AWAY if include_leave else frozenset({AttendanceStatus.ABSENT})
        open_points = _open_points_by_person(ctx)
        findings: list[Finding] = []
        for resource in ctx.project.resources:

            def is_away(meeting: StandupMeeting, key: str = resource.key) -> bool:
                return meeting.attendance_of(key) in away

            streak = ctx.consecutive_standup_streak(is_away)
            if len(streak) < threshold:
                continue
            statuses = [m.attendance_of(resource.key) for m in streak]
            unplanned = AttendanceStatus.ABSENT in statuses
            points = open_points.get(resource.key, 0.0)
            kind = "absent" if unplanned else "on leave"
            findings.append(
                Finding(
                    subject=f"person:{resource.key}",
                    title=f"{resource.display_name} {kind} for {len(streak)} consecutive "
                    "working days",
                    detail=f"{fmt_points(points)} open committed pts assigned in the current "
                    "sprint." if points else "No open committed points assigned.",
                    evidence=tuple(
                        Evidence(
                            SourceKind.MOM,
                            f"{m.meeting_date:%d %b}: {m.attendance_of(resource.key).value}",
                            m.source_ref,
                            m.meeting_date,
                        )
                        for m in streak
                    ),
                    metrics={
                        "person": resource.display_name,
                        "days": len(streak),
                        "open_points": points,
                    },
                    severity=float(len(streak)),
                    priority=None if unplanned else leave_priority,
                )
            )
        return findings


class MissingStandupRule(Rule):
    rule_id = "R09"
    track = Track.RESOURCE
    name = "Standup MOM missing"
    category = "Governance"
    description = "Working days in the look-back window with no MOM file."
    requires_any = frozenset({SourceKind.MOM})

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        lookback = settings.integer("lookback_working_days", 5)
        days = ctx.calendar.previous_working_days(ctx.today, lookback + 1)
        if not settings.flag("include_today", False):
            days = [d for d in days if d != ctx.today]
        days = days[:lookback]
        have = set(ctx.standups_by_date())
        missing = sorted(d for d in days if d not in have)
        if len(missing) < settings.integer("min_missing", 2):
            return []
        return [
            Finding(
                subject="mom-missing",
                title=f"No standup MOM for {len(missing)} of the last {len(days)} working days",
                detail="Missing: " + ", ".join(f"{d:%a %d %b}" for d in missing),
                evidence=tuple(
                    Evidence(SourceKind.MOM, f"No MOM file dated {d}", None, d) for d in missing
                ),
                metrics={"missing_days": len(missing), "lookback": len(days)},
                severity=float(len(missing)),
            )
        ]


class OverdueActionItemRule(Rule):
    rule_id = "R11"
    track = Track.COMMITMENT
    name = "Overdue MOM action items"
    category = "Follow-through"
    description = "Action items from standups that are past their due date and not closed."
    requires_any = frozenset({SourceKind.MOM})

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        findings: list[Finding] = []
        for action in ctx.action_items:
            if action.is_closed or action.due is None or action.due >= ctx.today:
                continue
            overdue = ctx.calendar.working_days_after(action.due, ctx.today)
            if overdue < settings.integer("min_overdue_working_days", 1):
                continue
            owner = action.owner or "no owner"
            findings.append(
                Finding(
                    subject=f"action:{action.fingerprint}",
                    title=f"Action overdue by {overdue} working day(s): {action.text[:80]}",
                    detail=f"Owner: {owner}. Due {action.due:%d %b}. Raised {action.raised_on:%d %b}.",
                    evidence=(
                        Evidence(
                            SourceKind.MOM,
                            f"Raised {action.raised_on}, due {action.due}",
                            action.source_ref,
                            action.raised_on,
                        ),
                    ),
                    metrics={"person": owner, "days": overdue},
                    severity=float(overdue),
                )
            )
        return findings


class ResourceOverloadRule(Rule):
    rule_id = "R12"
    track = Track.RESOURCE
    name = "Resource overloaded"
    category = "People"
    description = "Open committed points per person above their allocated sprint capacity."
    requires_any = frozenset({SourceKind.JIRA, SourceKind.SPRINT_METRICS})

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        if ctx.current_sprint is None:
            return []
        if ctx.sprint_remaining_working_days() < settings.integer("min_remaining_days", 2):
            return []  # end-of-sprint pressure is covered by R01/R02; capacity math is noise here
        base = ctx.project.capacity_points_per_person or settings.number(
            "default_points_per_person", 13
        )
        remaining_ratio = 1.0
        total = ctx.sprint_total_working_days()
        if total and settings.flag("scale_by_remaining_days", True):
            remaining_ratio = max(ctx.sprint_remaining_working_days() + 1, 1) / total
        findings: list[Finding] = []
        for person, points in sorted(_open_points_by_person(ctx).items()):
            resource: Resource | None = ctx.project.resource(person)
            allocation = (resource.allocation_pct if resource else 100) / 100
            capacity = base * allocation * remaining_ratio
            if capacity <= 0 or points <= capacity * (1 + settings.number("tolerance_pct", 20) / 100):
                continue
            name = resource.display_name if resource else person
            findings.append(
                Finding(
                    subject=f"person:{person}",
                    title=f"{name} holds {fmt_points(round(points, 1))} open pts vs "
                    f"~{capacity:.0f} pts capacity left",
                    detail=f"Allocation {allocation:.0%}; capacity scaled to remaining sprint days.",
                    evidence=(
                        Evidence(
                            SourceKind.SPRINT_METRICS,
                            f"Open committed points assigned to {name}: {points:g}",
                            ctx.current_sprint.reference,
                        ),
                    ),
                    metrics={"person": name, "open_points": points, "capacity": round(capacity)},
                    severity=points - capacity,
                )
            )
        return findings


class NoStandupUpdateRule(Rule):
    rule_id = "R15"
    track = Track.RESOURCE
    name = "Repeatedly missing from standup"
    category = "People"
    description = (
        "Team member recorded as having missed the standup, or not mentioned at all, in N "
        "consecutive MOMs. Leave and absence are excluded (handled by R08)."
    )
    requires_any = frozenset({SourceKind.MOM})

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        threshold = settings.integer("consecutive_meetings", 3)
        silent_states = {AttendanceStatus.NOT_MENTIONED, AttendanceStatus.MISSED_STANDUP}
        # Only people who took part in at least one recent standup (keeps onsite/client names out).
        participants = {a.resource_key for m in ctx.standups for a in m.attendance
                        if a.resource_key and a.status is not AttendanceStatus.NOT_MENTIONED}
        findings: list[Finding] = []
        for resource in ctx.project.resources:
            if not resource.expected_in_standup or resource.is_client or resource.key not in participants:
                continue

            def silent(meeting: StandupMeeting, key: str = resource.key) -> bool:
                return meeting.attendance_of(key) in silent_states

            streak = ctx.consecutive_standup_streak(silent)
            if len(streak) < threshold:
                continue
            missed = sum(
                1 for m in streak if m.attendance_of(resource.key) is AttendanceStatus.MISSED_STANDUP
            )
            findings.append(
                Finding(
                    subject=f"person:{resource.key}",
                    title=f"{resource.display_name} missing from {len(streak)} consecutive standups",
                    detail=f"Recorded as 'missed' in {missed} and not mentioned in "
                    f"{len(streak) - missed} of them; no leave recorded.",
                    evidence=tuple(
                        Evidence(
                            SourceKind.MOM,
                            m.attendance_of(resource.key).value.replace("_", " "),
                            m.source_ref,
                            m.meeting_date,
                        )
                        for m in streak
                    ),
                    metrics={"person": resource.display_name, "days": len(streak)},
                    severity=float(len(streak)),
                )
            )
        return findings
