"""Three management tracks per project - Commitment, Delivery, Resource presence.

Pure, deterministic calculations over sprint metrics and standup records. Every metric carries
its RAG status and a human-readable reason; thresholds come from configuration (portfolio
defaults + per-project ``healthRules``). Missing data is reported as NO_DATA, never guessed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from app.domain.entities import Project, Sprint, StandupMeeting, WorkItem
from app.domain.enums import AttendanceStatus, HealthStatus, WorkItemType, WorkState
from app.domain.value_objects import WorkingCalendar


class Rag(StrEnum):
    GREEN = "green"
    AMBER = "amber"
    RED = "red"
    NO_DATA = "no_data"


_RAG_ORDER = {Rag.NO_DATA: 0, Rag.GREEN: 1, Rag.AMBER: 2, Rag.RED: 3}


def worst(statuses: Sequence[Rag]) -> Rag:
    real = [s for s in statuses if s is not Rag.NO_DATA]
    return max(real, key=_RAG_ORDER.__getitem__) if real else Rag.NO_DATA


class Track(StrEnum):
    COMMITMENT = "commitment"
    DELIVERY = "delivery"
    RESOURCE = "resource"


@dataclass(frozen=True)
class TrackThresholds:
    """Engagement-manager tunable thresholds (portfolio defaults overridden per project)."""

    weight_commitment: float = 40
    weight_delivery: float = 35
    weight_resource: float = 25
    band_excellent: float = 90
    band_healthy: float = 75
    band_at_risk: float = 60
    # commitment
    minimum_sprint_progress: float = 70
    amber_gap_pct: float = 10
    red_gap_pct: float = 25
    commitment_grace_days: int = 2
    # delivery
    max_crc_count: int = 10
    max_bounceback_count: int = 5
    max_external_defects: int = 0
    max_review_days: float = 3
    amber_ratio: float = 0.7
    # resource
    minimum_attendance: float = 85
    max_leave_pct: float = 20
    missed_standup_streak: int = 2
    long_absence_days: int = 3
    participation_window: int = 10


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    value: float | int | str | None
    unit: str = ""
    status: Rag = Rag.NO_DATA
    hint: str | None = None


@dataclass(frozen=True)
class TrackScore:
    track: Track
    status: Rag
    score: float | None
    headline: str
    metrics: tuple[Metric, ...] = ()
    reasons: tuple[str, ...] = ()
    as_of: str | None = None

    def metric(self, key: str) -> Metric | None:
        return next((m for m in self.metrics if m.key == key), None)


@dataclass(frozen=True)
class PersonPresence:
    key: str
    name: str
    today: AttendanceStatus
    missed_streak: int
    away_streak: int
    critical: bool


@dataclass(frozen=True)
class Scorecard:
    commitment: TrackScore
    delivery: TrackScore
    resource: TrackScore
    health_score: float | None
    health: HealthStatus
    team_size: int
    people: tuple[PersonPresence, ...] = field(default_factory=tuple)

    @property
    def tracks(self) -> tuple[TrackScore, TrackScore, TrackScore]:
        return (self.commitment, self.delivery, self.resource)


@dataclass(frozen=True)
class ScorecardInputs:
    project: Project
    today: date
    current_sprint: Sprint | None
    current_items: tuple[WorkItem, ...]
    sprints: tuple[Sprint, ...]
    standups: tuple[StandupMeeting, ...]
    thresholds: TrackThresholds
    team_size: int | None = None

    @property
    def calendar(self) -> WorkingCalendar:
        return self.project.calendar


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, value))


def _penalty_score(statuses: Sequence[Rag], *, amber: float = 15, red: float = 35) -> float | None:
    real = [s for s in statuses if s is not Rag.NO_DATA]
    if not real:
        return None
    return _clamp(100 - sum(amber for s in real if s is Rag.AMBER) - sum(red for s in real if s is Rag.RED))


def _against_max(value: float | None, maximum: float, ratio: float) -> Rag:
    if value is None:
        return Rag.NO_DATA
    if value > maximum:
        return Rag.RED
    if maximum > 0 and value >= maximum * ratio:
        return Rag.AMBER
    return Rag.GREEN


def closed_sprints(inputs: ScorecardInputs) -> list[Sprint]:
    return sorted(
        (s for s in inputs.sprints if s.end is not None and s.end < inputs.today and s.committed_points),
        key=lambda s: s.end or inputs.today,
    )


# ---------------------------------------------------------------------------- commitment
def commitment_track(inputs: ScorecardInputs) -> TrackScore:
    t = inputs.thresholds
    sprint = inputs.current_sprint
    history = closed_sprints(inputs)
    metrics: list[Metric] = []
    reasons: list[str] = []
    last = history[-1] if history else None
    if last is not None and last.committed_points:
        ratio = (last.completed_points or 0) / last.committed_points * 100
        metrics.append(Metric("last_sprint_ratio", f"Last sprint ({last.name}) delivered", round(ratio),
                              "%", Rag.GREEN if ratio >= 90 else Rag.AMBER if ratio >= 75 else Rag.RED,
                              f"{last.completed_points or 0:g} of {last.committed_points:g} pts"))
    recent = history[-3:]
    previous = history[-6:-3]
    if recent and previous:
        recent_avg = sum(s.completed_points or 0 for s in recent) / len(recent)
        prev_avg = sum(s.completed_points or 0 for s in previous) / len(previous)
        if prev_avg > 0:
            change = (recent_avg - prev_avg) / prev_avg * 100
            metrics.append(Metric("velocity_change", "Velocity change (last 3 vs prior 3)", round(change), "%",
                                  Rag.GREEN if change > -10 else Rag.AMBER if change > -25 else Rag.RED,
                                  f"{recent_avg:.1f} vs {prev_avg:.1f} pts/sprint"))
    slipped = sum(1 for s in recent if (s.completed_points or 0) < (s.committed_points or 0))
    if recent:
        metrics.append(Metric("slippage", "Sprints missed (last 3)", slipped, "",
                              Rag.GREEN if slipped == 0 else Rag.AMBER if slipped == 1 else Rag.RED))

    if sprint is None or sprint.start is None or sprint.end is None:
        return TrackScore(Track.COMMITMENT, worst([m.status for m in metrics]) if metrics else Rag.NO_DATA,
                          _penalty_score([m.status for m in metrics]),
                          "No current sprint in the metrics workbook", tuple(metrics),
                          ("No sprint covers today - update the sprint metrics workbook.",))

    total = inputs.calendar.count_working_days(sprint.start, sprint.end)
    elapsed = inputs.calendar.count_working_days(sprint.start, min(inputs.today, sprint.end))
    remaining = inputs.calendar.working_days_after(inputs.today, sprint.end)
    committed_items = [i for i in inputs.current_items if not i.is_stretch and i.item_type is not WorkItemType.DEFECT]
    committed = sprint.committed_points or sum(i.points or 0 for i in committed_items)
    done = sum(i.points or 0 for i in committed_items if i.state is WorkState.DONE)
    testing = sum(i.points or 0 for i in committed_items if i.state is WorkState.IN_TESTING)
    pending = [i for i in committed_items if i.is_open]
    metrics[:0] = [
        Metric("sprint_day", "Sprint day", f"{elapsed} of {total}", "", Rag.GREEN, f"{remaining} working day(s) left"),
        Metric("committed", "Sprint commitment", committed or None, "pts"),
        Metric("completed", "Completed", done, "pts"),
        Metric("remaining", "Remaining", max(committed - done, 0) if committed else None, "pts",
               hint=f"{testing:g} pts in testing"),
        Metric("pending_stories", "Pending stories", len(pending)),
    ]
    if not committed:
        status = Rag.NO_DATA if elapsed <= t.commitment_grace_days else Rag.AMBER
        reason = (f"{sprint.name} started {sprint.start:%d %b}; commitment not recorded yet"
                  if status is Rag.NO_DATA else
                  f"{sprint.name}: no commitment or stories recorded after {elapsed} working days")
        return TrackScore(Track.COMMITMENT, status, None if status is Rag.NO_DATA else 70.0, reason,
                          tuple(metrics), (reason,), sprint.name)
    if not committed_items:
        status = Rag.NO_DATA if elapsed <= t.commitment_grace_days else Rag.AMBER
        reason = (f"{sprint.name}: {committed:g} pts committed but no story rows in the status sheet - "
                  "progress cannot be measured")
        return TrackScore(Track.COMMITMENT, status, None if status is Rag.NO_DATA else 70.0, reason,
                          tuple(metrics), (reason,), sprint.name)
    unknown = sum(i.points or 0 for i in committed_items if i.state is WorkState.UNKNOWN)
    if unknown and unknown / committed > 0.3:
        reasons.append(f"{unknown:g} pts have unrecognised statuses - add them to statusMapping")

    progress = done / committed * 100
    progress_with_testing = (done + testing * 0.5) / committed * 100
    expected = elapsed / total * 100 if total else 0
    gap = expected - progress_with_testing
    days_behind = max(gap, 0) / 100 * total
    if gap <= t.amber_gap_pct:
        status = Rag.GREEN
    elif gap <= t.red_gap_pct:
        status = Rag.AMBER
    else:
        status = Rag.RED
    if remaining <= 1 and progress < t.minimum_sprint_progress:
        status = Rag.RED
        reasons.append(f"Sprint ends in {remaining} day(s) with only {progress:.0f}% done "
                       f"(minimum {t.minimum_sprint_progress:.0f}%)")
    metrics[1:1] = [
        Metric("progress", "Sprint goal progress", round(progress), "%", status,
               f"plan {expected:.0f}% by day {elapsed}"),
        Metric("commitment_vs_plan", "Commitment vs plan", round(progress_with_testing - expected), "pp", status,
               "testing counted at 50%"),
        Metric("days_behind", "Days behind schedule", round(days_behind, 1), "d",
               Rag.GREEN if days_behind < 1 else Rag.AMBER if days_behind < 2.5 else Rag.RED),
    ]
    if gap > t.amber_gap_pct:
        reasons.append(f"{progress:.0f}% done vs {expected:.0f}% planned on day {elapsed}/{total}")
    score = _clamp(100 - max(gap, 0) * 2)
    if last is not None and last.committed_points and (last.completed_points or 0) / last.committed_points < 0.8:
        score = _clamp(score - 10)
        reasons.append(f"{last.name} delivered {last.completed_points or 0:g}/{last.committed_points:g} pts")
    headline = {Rag.GREEN: "On track", Rag.AMBER: "At risk", Rag.RED: "Delayed"}[status]
    return TrackScore(Track.COMMITMENT, status, round(score, 1),
                      f"{headline} - {progress:.0f}% done, day {elapsed}/{total}", tuple(metrics),
                      tuple(reasons), sprint.name)


# ---------------------------------------------------------------------------- delivery
def _quality_sprint(inputs: ScorecardInputs) -> Sprint | None:
    """The current sprint if it already has quality data, else the latest sprint that does."""
    candidates = [s for s in inputs.sprints if s.quality is not None and s.quality.has_data
                  and s.start is not None and s.start <= inputs.today]
    current = inputs.current_sprint
    if current is not None and current.quality is not None and current.quality.has_data:
        return current
    return max(candidates, key=lambda s: s.start or inputs.today) if candidates else None


def delivery_track(inputs: ScorecardInputs) -> TrackScore:
    t = inputs.thresholds
    sprint = _quality_sprint(inputs)
    items = [i for i in inputs.current_items]
    reasons: list[str] = []
    metrics: list[Metric] = []
    quality = sprint.quality if sprint else None
    crc = quality.total_crc if quality else None
    crc_items = sum(i.crc_comments for i in items)
    if crc is None and crc_items:
        crc = crc_items
    crc_status = _against_max(crc, t.max_crc_count, t.amber_ratio)
    hint = None
    if quality and quality.total_crc is not None:
        hint = f"peer {quality.peer_crc or 0} · onsite {quality.onsite_crc or 0} · client {quality.client_crc or 0}"
    metrics.append(Metric("crc", "Code review comments", crc, "", crc_status, hint))
    bounce = quality.bouncebacks if quality else None
    bounce_status = _against_max(bounce, t.max_bounceback_count, t.amber_ratio)
    metrics.append(Metric("bouncebacks", "Story bouncebacks", bounce, "", bounce_status))
    reopened = sum(1 for i in items if "reopen" in i.status.lower())
    metrics.append(Metric("reopened", "Reopened items", reopened if items else None, "",
                          Rag.NO_DATA if not items else Rag.GREEN if reopened == 0 else Rag.AMBER))
    external = quality.external_defects if quality else None
    external_status = Rag.NO_DATA if external is None else (Rag.RED if external > t.max_external_defects else Rag.GREEN)
    metrics.append(Metric("external_defects", "Defect leakage (client-found)", external, "", external_status))
    internal = quality.internal_defects if quality else None
    metrics.append(Metric("internal_defects", "Internal defects", internal, "",
                          Rag.NO_DATA if internal is None else Rag.GREEN))
    if quality and quality.qa_defects_rejected is not None:
        metrics.append(Metric("qa_rejected", "QA defects rejected / bounced", quality.qa_defects_rejected, "",
                              Rag.GREEN if quality.qa_defects_rejected == 0 else Rag.AMBER))
    reviews = [d for d in (i.review_days for i in items) if d is not None]
    avg_review = sum(reviews) / len(reviews) if reviews else None
    review_status = Rag.NO_DATA if avg_review is None else (
        Rag.RED if avg_review > t.max_review_days else Rag.AMBER if avg_review > t.max_review_days * t.amber_ratio else Rag.GREEN)
    metrics.append(Metric("review_days", "Avg review turnaround", None if avg_review is None else round(avg_review, 1),
                          "d", review_status, f"{len(reviews)} PR(s)" if reviews else None))
    metrics.append(Metric("failed_deployments", "Failed deployments", None, "", Rag.NO_DATA,
                          "no deployment data source configured"))
    trend_status, trend_text = _defect_trend(inputs)
    metrics.append(Metric("defect_trend", "Quality trend (last 3 sprints)", trend_text, "", trend_status))
    for metric in metrics:
        if metric.status is Rag.RED:
            reasons.append(f"{metric.label}: {metric.value}{metric.unit} above limit")
        elif metric.status is Rag.AMBER and metric.key in ("crc", "bouncebacks", "review_days", "defect_trend"):
            reasons.append(f"{metric.label}: {metric.value}{metric.unit} approaching limit")
    status = worst([m.status for m in metrics])
    score = _penalty_score([m.status for m in metrics if m.key != "failed_deployments"])
    if status is Rag.NO_DATA:
        return TrackScore(Track.DELIVERY, Rag.NO_DATA, None, "No delivery-quality data recorded yet",
                          tuple(metrics), ("Remarks counters (CRC, bouncebacks, defects) not filled in.",))
    headline = {Rag.GREEN: "Healthy", Rag.AMBER: "Needs attention", Rag.RED: "Immediate action required"}[status]
    detail = " · ".join(
        part for part in (
            f"{crc} CRC" if crc is not None else None,
            f"{bounce} bouncebacks" if bounce is not None else None,
            f"{external} client defects" if external else None,
        ) if part
    ) or "limited data"
    return TrackScore(Track.DELIVERY, status, score, f"{headline} - {detail}", tuple(metrics),
                      tuple(reasons), sprint.name if sprint else None)


def _defect_trend(inputs: ScorecardInputs) -> tuple[Rag, str | None]:
    series = [s for s in sorted(inputs.sprints, key=lambda s: s.start or inputs.today)
              if s.quality is not None and s.quality.has_data and (s.start or inputs.today) <= inputs.today][-3:]
    if len(series) < 2:
        return Rag.NO_DATA, None
    values = [(s.quality.total_defects or 0) + (s.quality.total_crc or 0) for s in series if s.quality]
    text = " → ".join(str(v) for v in values)
    if values[-1] > values[-2] and (len(values) < 3 or values[-2] >= values[-3]) and values[-1] > 0:
        return (Rag.RED if len(values) == 3 and values[-1] > values[0] * 1.5 else Rag.AMBER), f"rising {text}"
    return Rag.GREEN, f"stable {text}" if values[-1] == values[-2] else f"improving {text}" if values[-1] < values[-2] else text


# ---------------------------------------------------------------------------- resource
def standup_members(inputs: ScorecardInputs) -> list[str]:
    """People expected in standup who actually appeared in recent MOMs (keeps rosters honest)."""
    seen = {a.resource_key for m in inputs.standups for a in m.attendance if a.resource_key}
    seen |= {u.resource_key for m in inputs.standups for u in m.updates if u.resource_key}
    return [r.key for r in inputs.project.resources if r.expected_in_standup and not r.is_client and r.key in seen]


def resource_track(inputs: ScorecardInputs) -> tuple[TrackScore, tuple[PersonPresence, ...]]:
    t = inputs.thresholds
    meetings = sorted((m for m in inputs.standups if m.meeting_date <= inputs.today), key=lambda m: m.meeting_date)
    members = standup_members(inputs)
    metrics: list[Metric] = []
    reasons: list[str] = []
    sprint = inputs.current_sprint
    unplanned = sum(sprint.unplanned_leave_days.values()) if sprint and sprint.unplanned_leave_days else None
    planned = sprint.planned_leave_days if sprint else None
    if not meetings or not members:
        if unplanned is not None:
            metrics.append(Metric("unplanned_leave", "Unplanned leave this sprint", unplanned, "d", Rag.GREEN))
        return (TrackScore(Track.RESOURCE, Rag.NO_DATA, None, "No standup MOMs to assess attendance",
                           tuple(metrics), ("No MOM files found in the look-back window.",)), ())
    latest = meetings[-1]
    stale = inputs.calendar.working_days_after(latest.meeting_date, inputs.today) > 2
    people: list[PersonPresence] = []
    critical_keys = {r.key for r in inputs.project.resources if r.critical}
    for key in members:
        resource = inputs.project.resource(key)
        assert resource is not None
        missed_count = away_count = 0
        for meeting in reversed(meetings):
            if meeting.attendance_of(key) is AttendanceStatus.MISSED_STANDUP:
                missed_count += 1
            else:
                break
        for meeting in reversed(meetings):
            if meeting.attendance_of(key) in (AttendanceStatus.ON_LEAVE, AttendanceStatus.ABSENT):
                away_count += 1
            else:
                break
        people.append(PersonPresence(key, resource.display_name, latest.attendance_of(key), missed_count,
                                     away_count, key in critical_keys))
    team = len(members)
    on_leave = [p for p in people if p.today in (AttendanceStatus.ON_LEAVE, AttendanceStatus.ABSENT)]
    partial = [p for p in people if p.today is AttendanceStatus.PARTIAL_LEAVE]
    attended = [p for p in people if p.today in (AttendanceStatus.PRESENT, AttendanceStatus.PARTIAL_LEAVE)]
    availability = (team - len(on_leave) - 0.5 * len(partial)) / team * 100
    attendance = len(attended) / team * 100
    leave_pct = (len(on_leave) + 0.5 * len(partial)) / team * 100
    window = meetings[-t.participation_window:]
    expected_slots = attended_slots = 0
    for meeting in window:
        for key in members:
            slot = meeting.attendance_of(key)
            if slot in (AttendanceStatus.ON_LEAVE, AttendanceStatus.ABSENT):
                continue
            expected_slots += 1
            if slot in (AttendanceStatus.PRESENT, AttendanceStatus.PARTIAL_LEAVE):
                attended_slots += 1
    participation = attended_slots / expected_slots * 100 if expected_slots else None
    permissions = sum(1 for m in meetings if sprint and sprint.contains(m.meeting_date)
                      for a in m.attendance if a.status is AttendanceStatus.PARTIAL_LEAVE)

    label_day = f"{latest.meeting_date:%d %b}" + (" (stale)" if stale else "")
    att_status = Rag.GREEN if attendance >= t.minimum_attendance else Rag.AMBER if attendance >= t.minimum_attendance - 15 else Rag.RED
    leave_status = Rag.RED if leave_pct > t.max_leave_pct else Rag.AMBER if leave_pct > t.max_leave_pct / 2 else Rag.GREEN
    part_status = Rag.NO_DATA if participation is None else (
        Rag.GREEN if participation >= t.minimum_attendance else Rag.AMBER if participation >= t.minimum_attendance - 15 else Rag.RED)
    missed = [p for p in people if p.missed_streak >= t.missed_standup_streak]
    long_away = [p for p in people if p.away_streak >= t.long_absence_days]
    critical_away = [p for p in people if p.critical and p.today in (AttendanceStatus.ON_LEAVE, AttendanceStatus.ABSENT)]
    metrics += [
        Metric("team_size", "Team in standup", team),
        Metric("attendance", f"Attendance ({label_day})", round(attendance), "%", att_status,
               f"{len(attended)} of {team} attended"),
        Metric("availability", "Availability today", round(availability), "%",
               Rag.GREEN if availability >= t.minimum_attendance else Rag.AMBER),
        Metric("on_leave", "On leave / absent", len(on_leave), "", leave_status,
               ", ".join(p.name.split()[0] for p in on_leave) or None),
        Metric("permissions", "Half-day / permissions this sprint", permissions, "",
               Rag.GREEN if permissions <= 2 else Rag.AMBER),
        Metric("participation", f"Standup participation (last {len(window)})",
               None if participation is None else round(participation), "%", part_status),
        Metric("missed_standups", "Missing standups repeatedly", len(missed), "",
               Rag.GREEN if not missed else Rag.AMBER, ", ".join(p.name.split()[0] for p in missed) or None),
        Metric("long_absence", f"Away {t.long_absence_days}+ standups", len(long_away), "",
               Rag.GREEN if not long_away else Rag.RED if any(p.critical for p in long_away) else Rag.AMBER,
               ", ".join(p.name.split()[0] for p in long_away) or None),
        Metric("critical_available", "Critical resources available",
               "not configured" if not critical_keys else ("no" if critical_away else "yes"), "",
               Rag.NO_DATA if not critical_keys else Rag.RED if critical_away else Rag.GREEN,
               ", ".join(p.name for p in critical_away) or None),
    ]
    if unplanned is not None:
        metrics.append(Metric("unplanned_leave", "Unplanned leave this sprint", unplanned, "d",
                              Rag.GREEN if unplanned < 2 else Rag.AMBER,
                              ", ".join(f"{k} {v:g}" for k, v in sprint.unplanned_leave_days.items()) if sprint else None))
    if planned is not None:
        metrics.append(Metric("planned_leave", "Planned leave this sprint", planned, "d", Rag.GREEN))
    if leave_status is Rag.RED:
        reasons.append(f"{leave_pct:.0f}% of the team on leave ({', '.join(p.name for p in on_leave)})")
    if critical_away:
        reasons.append(f"Critical resource away: {', '.join(p.name for p in critical_away)}")
    if missed:
        reasons.append("Repeatedly missing standups: " + ", ".join(f"{p.name} ({p.missed_streak})" for p in missed))
    if long_away:
        reasons.append("Long absence: " + ", ".join(f"{p.name} ({p.away_streak} standups)" for p in long_away))
    if att_status is not Rag.GREEN:
        reasons.append(f"Attendance {attendance:.0f}% on {label_day} (minimum {t.minimum_attendance:.0f}%)")
    statuses = [m.status for m in metrics]
    status = worst(statuses)
    headline = {Rag.GREEN: "Stable attendance", Rag.AMBER: "Watch attendance", Rag.RED: "Resource concern",
                Rag.NO_DATA: "No data"}[status]
    return (TrackScore(Track.RESOURCE, status, _penalty_score(statuses),
                       f"{headline} - {len(attended)}/{team} at standup {label_day}", tuple(metrics),
                       tuple(reasons), latest.meeting_date.isoformat()), tuple(people))


# ---------------------------------------------------------------------------- health
def health_band(score: float | None, t: TrackThresholds) -> HealthStatus:
    if score is None:
        return HealthStatus.UNKNOWN
    if score >= t.band_excellent:
        return HealthStatus.EXCELLENT
    if score >= t.band_healthy:
        return HealthStatus.HEALTHY
    if score >= t.band_at_risk:
        return HealthStatus.AT_RISK
    return HealthStatus.CRITICAL


def compute_scorecard(inputs: ScorecardInputs) -> Scorecard:
    t = inputs.thresholds
    commitment = commitment_track(inputs)
    delivery = delivery_track(inputs)
    resource, people = resource_track(inputs)
    weighted = [(commitment.score, t.weight_commitment), (delivery.score, t.weight_delivery),
                (resource.score, t.weight_resource)]
    available = [(s, w) for s, w in weighted if s is not None and w > 0]
    total_weight = sum(w for _, w in available)
    health_score = round(sum(s * w for s, w in available) / total_weight, 1) if available and total_weight else None
    team = inputs.team_size or len(standup_members(inputs)) or len(inputs.project.resources)
    return Scorecard(commitment, delivery, resource, health_score, health_band(health_score, t), team, people)
