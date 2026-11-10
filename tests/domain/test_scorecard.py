from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from app.domain.entities import Resource, Sprint, SprintQuality, StandupMeeting, WorkItem
from app.domain.enums import AttendanceStatus, HealthStatus, WorkState
from app.domain.scorecard import (
    Rag,
    ScorecardInputs,
    TrackThresholds,
    commitment_track,
    compute_scorecard,
    delivery_track,
    health_band,
    resource_track,
    standup_members,
)
from tests.builders import item, project, sprint, standup

S6 = sprint(committed_points=20)  # Mon 3 Mar - Fri 14 Mar 2025, 10 working days
FRIDAY = date(2025, 3, 7)  # day 5 of 10 -> 50% expected
EVERYONE = ("raj", "kalai", "srini")


def inputs(
    today: date = FRIDAY,
    *,
    current: Sprint | None = S6,
    items: tuple[WorkItem, ...] = (),
    sprints: tuple[Sprint, ...] | None = None,
    standups: tuple[StandupMeeting, ...] = (),
    thresholds: TrackThresholds | None = None,
    **project_kw: object,
) -> ScorecardInputs:
    return ScorecardInputs(
        project=project(**project_kw),
        today=today,
        current_sprint=current,
        current_items=items,
        sprints=sprints if sprints is not None else ((current,) if current else ()),
        standups=standups,
        thresholds=thresholds or TrackThresholds(),
    )


def done_and_open(done: float, open_: float) -> tuple[WorkItem, ...]:
    return (item("1", WorkState.DONE, done), item("2", WorkState.IN_PROGRESS, open_))


# ---------------------------------------------------------------- commitment
def test_commitment_green_when_on_plan() -> None:
    track = commitment_track(inputs(items=done_and_open(10, 10)))
    assert track.status is Rag.GREEN
    assert track.score == 100
    assert track.metric("progress").value == 50  # type: ignore[union-attr]
    assert track.metric("sprint_day").value == "5 of 10"  # type: ignore[union-attr]
    assert track.as_of == S6.name


def test_commitment_amber_when_moderately_behind() -> None:
    track = commitment_track(inputs(items=done_and_open(7, 13)))  # 35% vs 50% planned
    assert track.status is Rag.AMBER
    assert track.score == 70
    assert track.metric("days_behind").status is Rag.AMBER  # type: ignore[union-attr]
    assert any("35% done vs 50% planned" in r for r in track.reasons)


def test_commitment_red_when_far_behind() -> None:
    track = commitment_track(inputs(items=done_and_open(0, 20)))
    assert track.status is Rag.RED
    assert track.headline.startswith("Delayed")


def test_commitment_red_on_last_day_below_minimum_progress() -> None:
    # Testing counted at 50% keeps the plan gap small, but only 50% is actually done on the last day.
    items = (item("1", WorkState.DONE, 10), item("2", WorkState.IN_TESTING, 10))
    track = commitment_track(inputs(date(2025, 3, 14), items=items))
    assert track.status is Rag.RED
    assert any("minimum 70%" in r for r in track.reasons)


def test_commitment_no_data_without_current_sprint() -> None:
    track = commitment_track(inputs(current=None))
    assert track.status is Rag.NO_DATA and track.score is None


def test_commitment_grace_period_without_stories() -> None:
    early = commitment_track(inputs(date(2025, 3, 4), items=()))
    assert early.status is Rag.NO_DATA and early.score is None
    late = commitment_track(inputs(date(2025, 3, 10), items=()))
    assert late.status is Rag.AMBER and late.score == 70


# ---------------------------------------------------------------- delivery
def quality_sprint(**counters: int) -> Sprint:
    return replace(S6, quality=SprintQuality(**counters))


def test_delivery_green_with_low_counters() -> None:
    s = quality_sprint(peer_crc=2, onsite_crc=1, client_crc=0, bouncebacks=0, internal_defects=1,
                       external_defects=0)
    track = delivery_track(inputs(current=s, items=(item("1"),)))
    assert track.status is Rag.GREEN
    assert track.metric("crc").value == 3  # type: ignore[union-attr]
    assert track.metric("crc").hint == "peer 2 · onsite 1 · client 0"  # type: ignore[union-attr]
    assert track.score == 100


def test_delivery_amber_when_approaching_limit() -> None:
    track = delivery_track(inputs(current=quality_sprint(peer_crc=8, bouncebacks=0)))
    assert track.status is Rag.AMBER
    assert track.metric("crc").status is Rag.AMBER  # type: ignore[union-attr]  # 8 >= 10 * 0.7


def test_delivery_red_on_limit_breach_or_leakage() -> None:
    over = delivery_track(inputs(current=quality_sprint(peer_crc=11)))
    assert over.status is Rag.RED and over.metric("crc").status is Rag.RED  # type: ignore[union-attr]
    leak = delivery_track(inputs(current=quality_sprint(peer_crc=0, external_defects=1)))
    assert leak.status is Rag.RED
    assert leak.metric("external_defects").status is Rag.RED  # type: ignore[union-attr]
    custom = delivery_track(inputs(current=quality_sprint(peer_crc=11),
                                   thresholds=TrackThresholds(max_crc_count=20)))
    assert custom.metric("crc").status is Rag.GREEN  # type: ignore[union-attr]


def test_delivery_no_data_without_counters() -> None:
    track = delivery_track(inputs())
    assert track.status is Rag.NO_DATA and track.score is None


def test_delivery_uses_latest_sprint_with_quality_data() -> None:
    previous = sprint("s5", date(2025, 2, 17), date(2025, 2, 28), quality=SprintQuality(bouncebacks=6))
    track = delivery_track(inputs(sprints=(previous, S6)))
    assert track.as_of == previous.name
    assert track.metric("bouncebacks").status is Rag.RED  # type: ignore[union-attr]


def test_delivery_rising_quality_trend() -> None:
    def q(key: str, start: date, crc: int) -> Sprint:
        return sprint(key, start, start, quality=SprintQuality(peer_crc=crc))

    series = (q("a", date(2025, 2, 3), 1), q("b", date(2025, 2, 17), 2), q("c", date(2025, 3, 3), 4))
    track = delivery_track(inputs(current=None, sprints=series))
    trend = track.metric("defect_trend")
    assert trend is not None and trend.status is Rag.RED and "rising" in str(trend.value)


# ---------------------------------------------------------------- resource
def meetings(latest: StandupMeeting) -> tuple[StandupMeeting, ...]:
    earlier = tuple(standup(d, present=EVERYONE) for d in (date(2025, 3, 5), date(2025, 3, 6)))
    return (*earlier, latest)


def test_resource_green_when_everyone_attends() -> None:
    track, people = resource_track(inputs(standups=meetings(standup(FRIDAY, present=EVERYONE))))
    assert track.status is Rag.GREEN
    assert track.metric("attendance").value == 100  # type: ignore[union-attr]
    assert {p.key for p in people} == set(EVERYONE)


def test_resource_red_when_a_third_of_the_team_is_away() -> None:
    latest = standup(FRIDAY, absent=["raj"], present=["kalai", "srini"])
    track, _ = resource_track(inputs(standups=meetings(latest)))
    assert track.status is Rag.RED
    assert track.metric("on_leave").status is Rag.RED  # type: ignore[union-attr]  # 33% > 20%
    assert track.metric("on_leave").hint == "Raj"  # type: ignore[union-attr]


def test_resource_amber_with_relaxed_thresholds() -> None:
    latest = standup(FRIDAY, leave=["raj"], present=["kalai", "srini"])
    t = TrackThresholds(max_leave_pct=40, minimum_attendance=60)
    track, _ = resource_track(inputs(standups=meetings(latest), thresholds=t))
    assert track.status is Rag.AMBER
    assert track.metric("participation").value == 100  # type: ignore[union-attr]  # leave is not counted


def test_resource_critical_person_away_is_red() -> None:
    team = (Resource("raj", "Raj Kumar", critical=True), Resource("kalai", "Kalaivani V"),
            Resource("srini", "Srinivasu P"), Resource("a", "Anu A"), Resource("b", "Bala B"),
            Resource("c", "Chitra C"))
    present = ("kalai", "srini", "a", "b", "c")
    latest = standup(FRIDAY, leave=["raj"], present=present)
    earlier = standup(date(2025, 3, 6), present=("raj", *present))
    track, people = resource_track(inputs(standups=(earlier, latest), resources=team))
    critical = track.metric("critical_available")
    assert critical is not None and critical.status is Rag.RED and critical.hint == "Raj Kumar"
    assert any("Critical resource away" in r for r in track.reasons)
    assert next(p for p in people if p.key == "raj").today is AttendanceStatus.ON_LEAVE


def test_resource_no_data_without_moms() -> None:
    track, people = resource_track(inputs())
    assert track.status is Rag.NO_DATA and track.score is None and people == ()


def test_standup_members_only_counts_people_seen_in_moms() -> None:
    i = inputs(standups=(standup(FRIDAY, present=["raj", "kalai"]),))
    assert standup_members(i) == ["raj", "kalai"]


# ---------------------------------------------------------------- health
@pytest.mark.parametrize(
    ("score", "expected"),
    [(100, HealthStatus.EXCELLENT), (90, HealthStatus.EXCELLENT), (89.9, HealthStatus.HEALTHY),
     (75, HealthStatus.HEALTHY), (74.9, HealthStatus.AT_RISK), (60, HealthStatus.AT_RISK),
     (59.9, HealthStatus.CRITICAL), (0, HealthStatus.CRITICAL), (None, HealthStatus.UNKNOWN)],
)
def test_health_band_boundaries(score: float | None, expected: HealthStatus) -> None:
    assert health_band(score, TrackThresholds()) is expected


def test_health_band_uses_configured_bands() -> None:
    assert health_band(80, TrackThresholds(band_excellent=80)) is HealthStatus.EXCELLENT


def test_health_renormalises_weights_over_tracks_with_data() -> None:
    # Commitment AMBER (70: points committed, no story rows after the grace period) + resource
    # GREEN (100); delivery has no data -> only the 40/25 weights are used.
    card = compute_scorecard(inputs(items=(), standups=meetings(standup(FRIDAY, present=EVERYONE))))
    assert card.delivery.status is Rag.NO_DATA and card.delivery.score is None
    assert card.commitment.score == 70 and card.resource.score == 100
    assert card.health_score == round((70 * 40 + 100 * 25) / 65, 1) == 81.5
    assert card.health is HealthStatus.HEALTHY
    assert card.team_size == 3


def test_reopened_items_count_as_delivery_data() -> None:
    track = delivery_track(inputs(items=(item("1", status="Reopened"),)))
    assert track.metric("reopened").status is Rag.AMBER  # type: ignore[union-attr]


def test_health_uses_all_three_weights_when_data_present() -> None:
    s = quality_sprint(peer_crc=11)  # delivery RED -> penalty score 65
    card = compute_scorecard(inputs(current=s, items=done_and_open(10, 10),
                                    standups=meetings(standup(FRIDAY, present=EVERYONE))))
    d = card.delivery.score
    assert d is not None and d < 100
    assert card.health_score == round((100 * 40 + d * 35 + 100 * 25) / 100, 1)


def test_health_zero_weight_and_no_data() -> None:
    card = compute_scorecard(inputs(current=None))
    assert card.health_score is None and card.health is HealthStatus.UNKNOWN
    t = TrackThresholds(weight_resource=0)
    weighted = compute_scorecard(inputs(items=(), thresholds=t,
                                        standups=meetings(standup(FRIDAY, present=EVERYONE))))
    assert weighted.health_score == 70  # resource weight 0 ignored, delivery has no data
