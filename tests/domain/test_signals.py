from __future__ import annotations

from datetime import date
from typing import Any

from app.domain.entities import MeetingStatement, StandupMeeting
from app.domain.enums import Priority, RiskCategory, RiskSeverity, WorkState
from app.domain.rules.mom_rules import StandupRiskRule, StuckItemInStandupRule
from app.domain.rules.signals import SignalCatalog, item_key
from tests.builders import ctx, item, settings, sprint

PARAMS: dict[str, Any] = {
    "ignore": ["no blockers", "re:received (?:the )?(?:necessary )?inputs"],
    "signals": {
        "technical_blocker": {"severity": "high", "label": "Blocked", "phrases": ["blocked", "on hold"]},
        "client_dependency": {"severity": "high", "label": "Waiting on client",
                              "phrases": ["no response", "waiting for * clarification",
                                          "re:\\bneeds? [^.;]{0,40}?inputs?\\b"]},
        "requirement_clarity": {"severity": "medium", "label": "Requirement unclear",
                                "phrases": ["clarification"]},
        "review_wait": {"severity": "low", "label": "Waiting for review",
                        "phrases": ["raised for * review", "pr provided"]},
    },
}
CATALOG = SignalCatalog.from_params(PARAMS)


def st(text: str, person: str | None = "Kalai", refs: tuple[str, ...] = ()) -> MeetingStatement:
    return MeetingStatement(text, person, person.lower() if person else None, refs)


def meeting(day: date, *statements: MeetingStatement) -> StandupMeeting:
    return StandupMeeting(day, f"{day}.txt", statements=statements)


# ---------------------------------------------------------------- catalog
def test_wildcards_regex_and_order() -> None:
    m = CATALOG.match(st("POV provided, and we are waiting for Rudy's clarification on the design"))
    assert m is not None and m.definition.category is RiskCategory.CLIENT_DEPENDENCY  # beats generic clarity
    assert CATALOG.match(st("Need Milan\u2019s inputs, will begin next stories")) is not None
    generic = CATALOG.match(st("Raised a clarification about the existing screen"))
    assert generic is not None and generic.definition.category is RiskCategory.REQUIREMENT_CLARITY


def test_ignore_and_no_match() -> None:
    assert CATALOG.match(st("No blockers for anyone today")) is None
    assert CATALOG.match(st("Raised a clarification, received the necessary inputs, continuing")) is None
    assert CATALOG.match(st("Working on story #3000.")) is None
    assert CATALOG.match(st("Unblocked now")) is None  # word boundary: not 'blocked'


def test_match_to_risk_carries_quote_owner_and_items() -> None:
    risk = CATALOG.risks(meeting(date(2026, 11, 4), st("Story #1346 is on hold", refs=("1346",))))[0]
    assert risk.severity is RiskSeverity.HIGH and risk.owner_key == "kalai"
    assert risk.quote == "Story #1346 is on hold" and risk.item_refs == ("1346",)
    assert risk.anchor == "technical_blocker:item:1346"
    assert item_key("MCS-1346") == item_key("#1346") == "1346"


# ---------------------------------------------------------------- R16 with phrases
D1, D2, D3 = date(2026, 10, 29), date(2026, 10, 30), date(2026, 11, 2)


def test_r16_alerts_from_phrases_and_counts_streak() -> None:
    meetings = (
        meeting(D2, st("Need Milan's inputs", "Florina")),
        meeting(D3, st("No response has been received for the clarification email yet", "Florina")),
    )
    findings = StandupRiskRule().evaluate(ctx(D3, standups=meetings), settings("R16", **PARAMS))
    assert len(findings) == 1
    f = findings[0]
    assert f.subject == "mom-risk:client_dependency:person:florina"
    assert f.priority is Priority.P2 and f.metrics["days"] == 2
    assert [e.observed_on for e in f.evidence] == [D3, D2]


def test_r16_low_severity_review_wait_is_not_an_alert() -> None:
    c = ctx(D3, standups=(meeting(D3, st("PR has been raised for internal code review", refs=("1346",))),))
    assert StandupRiskRule().evaluate(c, settings("R16", **PARAMS)) == []


# ---------------------------------------------------------------- R17 stuck item
def test_r17_item_waiting_in_three_of_last_four_and_p1_near_sprint_end() -> None:
    today = date(2026, 11, 4)
    meetings = (
        meeting(D1, st("Story #1346: PR has been raised for internal code review.", refs=("1346",))),
        meeting(D2, st("Story #1346: PR has been raised for internal code review.", refs=("1346",))),
        meeting(D3, st("Planning to review Hari's suggestions for Story #1346.", refs=("1346",))),
        meeting(today, st("POV provided for story #1346, waiting for Rudy's clarification", refs=("1346",))),
    )
    s21 = sprint("s21", date(2026, 10, 23), date(2026, 11, 5))
    current = (item("MCS-1346", WorkState.IN_TESTING, 3, sprint_key="s21"),)
    c = ctx(today, standups=meetings, current_sprint=s21, current_items=current)
    findings = StuckItemInStandupRule().evaluate(c, settings("R17", window_meetings=4, min_meetings=3, **PARAMS))
    assert len(findings) == 1
    f = findings[0]
    assert f.subject == "item:1346" and f.priority is Priority.P1
    assert "3 of the last 4 standups" in f.title
    assert "waiting for review" in f.detail and "waiting on client" in f.detail
    assert len(f.evidence) == 3


def test_r17_requires_item_in_latest_meeting() -> None:
    meetings = tuple(
        meeting(d, st("Story #1361 PR provided", refs=("1361",))) for d in (D1, D2)
    ) + (meeting(D3, st("Working on #2000", refs=("2000",))),)
    c = ctx(D3, standups=meetings)
    assert StuckItemInStandupRule().evaluate(c, settings("R17", min_meetings=2, **PARAMS)) == []


def test_r17_not_p1_when_sprint_has_time() -> None:
    meetings = tuple(meeting(d, st("#1346 on hold", refs=("1346",))) for d in (D1, D2, D3))
    s = sprint("s", date(2026, 10, 26), date(2026, 11, 13))
    c = ctx(D3, standups=meetings, current_sprint=s, current_items=(item("1346", sprint_key="s"),))
    findings = StuckItemInStandupRule().evaluate(c, settings("R17", **PARAMS))
    assert findings[0].priority is None


def test_one_risk_per_anchor_per_meeting() -> None:
    m = meeting(D3, st("Story is blocked"), st("Still on hold, blocked by infra"), st("No response from client"))
    risks = CATALOG.risks(m)
    assert [r.category for r in risks] == [RiskCategory.TECHNICAL_BLOCKER, RiskCategory.CLIENT_DEPENDENCY]
    assert risks[0].quote == "Story is blocked"
