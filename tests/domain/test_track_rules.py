from __future__ import annotations

from datetime import date

from app.domain.enums import HealthStatus, Priority
from app.domain.rules.base import Rule, RuleSettings
from app.domain.rules.catalog import builtin_rules
from app.domain.rules.track_rules import (
    AttendanceRule,
    BouncebackRule,
    CodeReviewCommentsRule,
    CriticalResourceRule,
    QualityTrendRule,
    TeamLeaveRule,
)
from app.domain.scorecard import (
    Metric,
    Rag,
    Scorecard,
    ScorecardInputs,
    Track,
    TrackScore,
    TrackThresholds,
    compute_scorecard,
)
from tests.builders import ctx, project, settings, sprint, standup

TODAY = date(2025, 3, 7)


def card(delivery: tuple[Metric, ...] = (), resource: tuple[Metric, ...] = ()) -> Scorecard:
    empty = TrackScore(Track.COMMITMENT, Rag.NO_DATA, None, "")
    return Scorecard(
        commitment=empty,
        delivery=TrackScore(Track.DELIVERY, Rag.GREEN, 100, "", delivery, as_of="Sprint 6"),
        resource=TrackScore(Track.RESOURCE, Rag.GREEN, 100, "", resource, as_of="2025-03-07"),
        health_score=100,
        health=HealthStatus.EXCELLENT,
        team_size=3,
    )


def run(rule: Rule, scorecard: Scorecard | None, rs: RuleSettings) -> list[str]:
    return [f.subject for f in rule.evaluate(ctx(TODAY, scorecard=scorecard), rs)]


def test_track_rules_need_a_scorecard() -> None:
    for rule in (CodeReviewCommentsRule(), BouncebackRule(), QualityTrendRule(), TeamLeaveRule(),
                 CriticalResourceRule(), AttendanceRule()):
        assert rule.evaluate(ctx(TODAY), settings(rule.rule_id)) == []


def test_r18_crc_fires_on_red_only_by_default() -> None:
    red = card(delivery=(Metric("crc", "Code review comments", 14, "", Rag.RED, "peer 8"),))
    findings = CodeReviewCommentsRule().evaluate(ctx(TODAY, scorecard=red), settings("R18"))
    assert len(findings) == 1
    f = findings[0]
    assert f.subject == "crc:Sprint 6" and f.priority is Priority.P2
    assert f.title == "14 code review comments in Sprint 6"
    assert "(peer 8)" in f.detail and f.severity == 14
    amber = card(delivery=(Metric("crc", "Code review comments", 8, "", Rag.AMBER),))
    assert run(CodeReviewCommentsRule(), amber, settings("R18")) == []
    green = card(delivery=(Metric("crc", "Code review comments", 1, "", Rag.GREEN),))
    assert run(CodeReviewCommentsRule(), green, settings("R18", alert_on_amber=True)) == []


def test_r19_bouncebacks_priorities_from_params() -> None:
    red = card(delivery=(Metric("bouncebacks", "Story bouncebacks", 6, "", Rag.RED),))
    f = BouncebackRule().evaluate(ctx(TODAY, scorecard=red), settings("R19", red_priority="P1"))
    assert [x.priority for x in f] == [Priority.P1]
    amber = card(delivery=(Metric("bouncebacks", "Story bouncebacks", 4, "", Rag.AMBER),))
    f = BouncebackRule().evaluate(ctx(TODAY, scorecard=amber),
                                  settings("R19", alert_on_amber=True, amber_priority="P3"))
    assert [(x.subject, x.priority) for x in f] == [("bounce:Sprint 6", Priority.P3)]
    assert run(BouncebackRule(), amber, settings("R19")) == []


def test_r20_leakage_and_trend() -> None:
    sc = card(delivery=(
        Metric("external_defects", "Defect leakage", 2, "", Rag.RED),
        Metric("defect_trend", "Quality trend", "rising 1 → 3", "", Rag.AMBER),
    ))
    assert run(QualityTrendRule(), sc, settings("R20")) == ["leak:Sprint 6"]
    assert run(QualityTrendRule(), sc, settings("R20", alert_on_amber=True)) == ["leak:Sprint 6", "quality-trend"]
    clean = card(delivery=(Metric("external_defects", "Defect leakage", 0, "", Rag.GREEN),))
    assert run(QualityTrendRule(), clean, settings("R20", alert_on_amber=True)) == []


def test_r21_team_leave() -> None:
    red = card(resource=(Metric("on_leave", "On leave / absent", 2, "", Rag.RED, "Raj, Kalai"),))
    findings = TeamLeaveRule().evaluate(ctx(TODAY, scorecard=red), settings("R21", red_priority="P1"))
    assert [f.subject for f in findings] == ["team-leave"]
    assert findings[0].priority is Priority.P1 and "Raj, Kalai" in findings[0].title
    green = card(resource=(Metric("on_leave", "On leave / absent", 0, "", Rag.GREEN),))
    assert run(TeamLeaveRule(), green, settings("R21")) == []


def test_r22_critical_resource() -> None:
    red = card(resource=(Metric("critical_available", "Critical resources available", "no", "", Rag.RED,
                                "Raj Kumar"),))
    findings = CriticalResourceRule().evaluate(ctx(TODAY, scorecard=red), settings("R22", red_priority="P1"))
    assert len(findings) == 1 and findings[0].metrics["person"] == "Raj Kumar"
    assert findings[0].priority is Priority.P1
    for status in (Rag.GREEN, Rag.NO_DATA, Rag.AMBER):
        other = card(resource=(Metric("critical_available", "x", "yes", "", status),))
        assert run(CriticalResourceRule(), other, settings("R22", alert_on_amber=True)) == []


def test_r23_participation() -> None:
    red = card(resource=(Metric("participation", "Standup participation (last 10)", 68, "%", Rag.RED),))
    findings = AttendanceRule().evaluate(ctx(TODAY, scorecard=red), settings("R23"))
    assert [f.subject for f in findings] == ["participation"]
    assert "68" in findings[0].title
    amber = card(resource=(Metric("participation", "Standup participation (last 10)", 80, "%", Rag.AMBER),))
    assert run(AttendanceRule(), amber, settings("R23", alert_on_amber=False)) == []
    assert run(AttendanceRule(), card(), settings("R23")) == []  # metric missing


def test_track_rules_on_a_computed_scorecard() -> None:
    p = project()
    s6 = sprint(committed_points=20)
    latest = standup(TODAY, absent=["raj", "kalai"], present=["srini"])
    earlier = standup(date(2025, 3, 6), present=["raj", "kalai", "srini"])
    sc = compute_scorecard(ScorecardInputs(p, TODAY, s6, (), (s6,), (earlier, latest), TrackThresholds()))
    c = ctx(TODAY, scorecard=sc)
    assert [f.subject for f in TeamLeaveRule().evaluate(c, settings("R21"))] == ["team-leave"]
    assert CriticalResourceRule().evaluate(c, settings("R22")) == []  # nobody marked critical
    assert CodeReviewCommentsRule().evaluate(c, settings("R18")) == []  # no CRC data


def test_catalog_lists_23_unique_rules_with_tracks() -> None:
    rules = builtin_rules()
    ids = [r.rule_id for r in rules]
    assert len(ids) == 23 and len(set(ids)) == 23
    assert ids[-6:] == ["R18", "R19", "R20", "R21", "R22", "R23"]
    tracks = {r.rule_id: r.track for r in rules}
    assert tracks["R18"] is Track.DELIVERY and tracks["R21"] is Track.RESOURCE
