from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

from app.domain.entities import AttendanceEntry, MeetingRisk, MeetingStatement, StandupMeeting
from app.domain.enums import AttendanceStatus, Priority, RiskCategory, RiskSeverity
from app.domain.rules.mom_rules import StandupRiskRule
from app.domain.rules.people_rules import NoStandupUpdateRule
from tests.builders import ctx, settings, standup

DAYS = (date(2026, 10, 29), date(2026, 10, 30), date(2026, 11, 2))
CLIENT = MeetingRisk(RiskCategory.CLIENT_DEPENDENCY, "Client has not answered the clarification",
                     RiskSeverity.HIGH, "No response has been received", "Kalaivani V", "kalai")


def _signals(severity: str = "high") -> dict[str, Any]:
    return {"signals": {"client_dependency": {"severity": severity, "label": "Waiting on client",
                                              "phrases": ["no response"]}}}


def _with_statement(day: date, text: str = "No response has been received") -> StandupMeeting:
    statement = MeetingStatement(text, "Kalaivani V", "kalai")
    return replace(standup(day, present=["kalai"]), statements=(statement,))


def test_standup_risk_priority_follows_severity() -> None:
    c = ctx(date(2026, 11, 2), standups=(_with_statement(DAYS[2]),))
    findings = StandupRiskRule().evaluate(c, settings("R16", min_severity="medium", **_signals()))
    assert len(findings) == 1
    f = findings[0]
    assert f.subject == "mom-risk:client_dependency:person:kalai"
    assert f.priority is Priority.P2
    assert f.evidence[0].summary == '"No response has been received"'


def test_recurring_risk_escalates_and_counts_days() -> None:
    meetings = tuple(_with_statement(d) for d in DAYS)
    findings = StandupRiskRule().evaluate(ctx(date(2026, 11, 2), standups=meetings),
                                          settings("R16", escalate_after_meetings=3, **_signals()))
    assert findings[0].priority is Priority.P1
    assert findings[0].metrics["days"] == 3
    assert "3 consecutive standups" in findings[0].title


def test_low_severity_filtered_and_stale_ignored() -> None:
    c = ctx(date(2026, 11, 2), standups=(_with_statement(DAYS[2]),))
    assert StandupRiskRule().evaluate(c, settings("R16", min_severity="medium", **_signals("low"))) == []
    stale = ctx(date(2026, 11, 10), standups=(_with_statement(DAYS[2]),))
    assert StandupRiskRule().evaluate(stale, settings("R16", **_signals())) == []


def test_no_signal_catalogue_means_no_alerts() -> None:
    c = ctx(date(2026, 11, 2), standups=(_with_statement(DAYS[2]),))
    assert StandupRiskRule().evaluate(c, settings("R16")) == []


def test_risk_anchor_prefers_item_then_owner() -> None:
    assert replace(CLIENT, item_refs=("1374",)).anchor == "client_dependency:item:1374"
    assert replace(CLIENT, owner_key=None).anchor == "client_dependency:general"


def test_missed_standup_streak_counts_for_r15_but_leave_does_not() -> None:
    def meeting(day: date, status: AttendanceStatus) -> StandupMeeting:
        return StandupMeeting(day, f"{day}.txt", attendance=(
            AttendanceEntry("Raj", "raj", status), AttendanceEntry("Kalai", "kalai", AttendanceStatus.PRESENT),
            AttendanceEntry("Srini", "srini", AttendanceStatus.PRESENT)))

    missed = tuple(meeting(d, AttendanceStatus.MISSED_STANDUP) for d in DAYS)
    findings = NoStandupUpdateRule().evaluate(ctx(date(2026, 11, 2), standups=missed), settings("R15"))
    assert [f.subject for f in findings] == ["person:raj"]
    leave = tuple(meeting(d, AttendanceStatus.ON_LEAVE) for d in DAYS)
    assert NoStandupUpdateRule().evaluate(ctx(date(2026, 11, 2), standups=leave), settings("R15")) == []
