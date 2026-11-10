"""Threshold rules over the three-track scorecard (no AI).

They turn RED/AMBER scorecard metrics into actionable alerts (who to call, what to ask), so the
Action Center and the project cards always agree. Thresholds live in the scorecard
(portfolio defaults + per-project ``healthRules``); these rules decide priority only.
"""

from __future__ import annotations

from app.domain.enums import Priority, SourceKind
from app.domain.rules.base import Finding, Rule, RuleContext, RuleSettings
from app.domain.scorecard import Metric, Rag, Track, TrackScore
from app.domain.value_objects import Evidence

_SPRINT_SOURCES = frozenset({SourceKind.SPRINT_METRICS, SourceKind.JIRA})
_MOM = frozenset({SourceKind.MOM})


def _metric(track: TrackScore | None, key: str) -> Metric | None:
    return track.metric(key) if track else None


def _priority(metric: Metric, settings: RuleSettings) -> Priority | None:
    if metric.status is Rag.RED:
        return settings.priority_param("red_priority", Priority.P2)
    if metric.status is Rag.AMBER and settings.flag("alert_on_amber", False):
        return settings.priority_param("amber_priority", Priority.P3)
    return None


def _finding(
    ctx: RuleContext, track: TrackScore, metric: Metric, settings: RuleSettings, *, subject: str,
    title: str, source: SourceKind, person: str = "",
) -> list[Finding]:
    priority = _priority(metric, settings)
    if priority is None:
        return []
    detail = f"{metric.label}: {metric.value}{metric.unit}" + (f" ({metric.hint})" if metric.hint else "")
    if track.as_of:
        detail += f" · as of {track.as_of}"
    return [
        Finding(
            subject=subject,
            title=title,
            detail=detail,
            evidence=(Evidence(source, detail, None, ctx.today),),
            metrics={"value": metric.value, "person": person, "sprint": track.as_of or ""},
            severity=float(metric.value) if isinstance(metric.value, (int, float)) else 1.0,
            priority=priority,
        )
    ]


class CodeReviewCommentsRule(Rule):
    rule_id = "R18"
    name = "Code review comments above limit"
    category = "Delivery quality"
    track = Track.DELIVERY
    description = "Total CRC (peer + onsite + client) in the sprint exceeds maxCRCCount."
    requires_any = _SPRINT_SOURCES

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        track = ctx.scorecard.delivery if ctx.scorecard else None
        metric = _metric(track, "crc")
        if track is None or metric is None:
            return []
        return _finding(ctx, track, metric, settings, subject=f"crc:{track.as_of}",
                        title=f"{metric.value} code review comments in {track.as_of}",
                        source=SourceKind.SPRINT_METRICS)


class BouncebackRule(Rule):
    rule_id = "R19"
    name = "Story bouncebacks above limit"
    category = "Delivery quality"
    track = Track.DELIVERY
    description = "Stories bounced back from QA / client exceed maxBouncebackCount."
    requires_any = _SPRINT_SOURCES

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        track = ctx.scorecard.delivery if ctx.scorecard else None
        metric = _metric(track, "bouncebacks")
        if track is None or metric is None:
            return []
        return _finding(ctx, track, metric, settings, subject=f"bounce:{track.as_of}",
                        title=f"{metric.value} story bouncebacks in {track.as_of}",
                        source=SourceKind.SPRINT_METRICS)


class QualityTrendRule(Rule):
    rule_id = "R20"
    name = "Defect leakage or rising quality risk"
    category = "Delivery quality"
    track = Track.DELIVERY
    description = (
        "Client-found (external) defects above maxExternalDefects, or CRC + defects rising across "
        "the last three sprints."
    )
    requires_any = _SPRINT_SOURCES

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        track = ctx.scorecard.delivery if ctx.scorecard else None
        if track is None:
            return []
        findings: list[Finding] = []
        leak = _metric(track, "external_defects")
        if leak is not None:
            findings += _finding(ctx, track, leak, settings, subject=f"leak:{track.as_of}",
                                 title=f"{leak.value} client-found defect(s) in {track.as_of}",
                                 source=SourceKind.SPRINT_METRICS)
        trend = _metric(track, "defect_trend")
        if trend is not None:
            findings += _finding(ctx, track, trend, settings, subject="quality-trend",
                                 title=f"Quality risk increasing ({trend.value})",
                                 source=SourceKind.SPRINT_METRICS)
        return findings


class TeamLeaveRule(Rule):
    rule_id = "R21"
    name = "Too much of the team on leave"
    category = "Resource presence"
    track = Track.RESOURCE
    description = "Share of the standup team on leave/absent today exceeds maxLeavePct (default 20%)."
    requires_any = _MOM

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        track = ctx.scorecard.resource if ctx.scorecard else None
        metric = _metric(track, "on_leave")
        if track is None or metric is None:
            return []
        return _finding(ctx, track, metric, settings, subject="team-leave",
                        title=f"{metric.value} team member(s) on leave today ({metric.hint})",
                        source=SourceKind.MOM)


class CriticalResourceRule(Rule):
    rule_id = "R22"
    name = "Critical resource unavailable"
    category = "Resource presence"
    track = Track.RESOURCE
    description = "A resource marked critical (lead, sole QA ...) is on leave or absent today."
    requires_any = _MOM

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        track = ctx.scorecard.resource if ctx.scorecard else None
        metric = _metric(track, "critical_available")
        if track is None or metric is None or metric.status is not Rag.RED:
            return []
        return _finding(ctx, track, metric, settings, subject="critical-resource",
                        title=f"Critical resource unavailable: {metric.hint}", source=SourceKind.MOM,
                        person=metric.hint or "")


class AttendanceRule(Rule):
    rule_id = "R23"
    name = "Standup participation below minimum"
    category = "Resource presence"
    track = Track.RESOURCE
    description = "Standup participation over recent MOMs is below minimumAttendance."
    requires_any = _MOM

    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        track = ctx.scorecard.resource if ctx.scorecard else None
        metric = _metric(track, "participation")
        if track is None or metric is None:
            return []
        return _finding(ctx, track, metric, settings, subject="participation",
                        title=f"{metric.label}: {metric.value}%",
                        source=SourceKind.MOM)
