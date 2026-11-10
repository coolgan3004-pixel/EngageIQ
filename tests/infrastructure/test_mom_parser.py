from __future__ import annotations

import json
from datetime import date

import pytest

from app.application.interfaces import SourceParseError, StaleSourceError
from app.domain.enums import AttendanceStatus
from app.infrastructure.mom.rule_based_parser import RuleBasedMOMParser, meeting_date_from_name
from app.infrastructure.mom.teams_export import decode_mom
from tests.builders import project

P = RuleBasedMOMParser()

TEAMS_HTML = (
    "<h2>TST Project Internal Standup MOM</h2>\n<p><strong>Date:</strong> 02\u2011Nov\u20112026<br>\n"
    "<strong>Time:</strong> 12:30 PM IST</p>\n<h3>Standup Summary</h3>\n<ol>\n"
    "<li>Morning stand-up conducted? \u2013 <strong>Yes</strong></li><li>Mode \u2013 Teams</li>"
    "<li>Not attended \u2013 1</li>"
    "<li>Any impediments/blockers for anyone \u2013 Srini: #397 on hold due to client requirement clarification</li>"
    "<li>PTO (planned/unplanned) \u2013 Raj (Second Half - Unplanned PTO)</li>"
    "<li>Missed \u2013 <strong>Kalai</strong></li><li>Appreciations \u2013 Nil</li></ol>\n"
    "<h3>Today's Task Details</h3>\n<ul>\n"
    "<li><strong>Srini</strong> \u2013 Continuing the analysis for <strong>Story #1374</strong>.</li>"
    "<li><strong>Kalai</strong> \u2013 Working on Smart Sense test cases. No response has been received "
    "for the clarification email yet.</li></ul>"
)


def teams_export(html: str, created: str = "2026-11-02T16:57:42.661Z") -> str:
    return json.dumps([{
        "id": "1", "messageType": "message", "createdDateTime": created,
        "from": {"user": {"displayName": "Kalaivani V"}},
        "body": {"contentType": "html", "content": html},
    }])


# ---------------------------------------------------------------- decoding
def test_decode_teams_export_to_clean_text() -> None:
    doc = decode_mom(teams_export(TEAMS_HTML))
    assert doc.source_format == "teams_json"
    assert doc.author == "Kalaivani V"
    assert doc.created_at is not None and doc.created_at.date() == date(2026, 11, 2)
    assert "Date: 02-Nov-2026" in doc.text  # non-breaking hyphens normalised
    assert "1. Morning stand-up conducted? \u2013 Yes" in doc.text
    assert "- Srini \u2013 Continuing the analysis for Story #1374." in doc.text


def test_decode_plain_and_html() -> None:
    assert decode_mom("1.Raj - working").source_format == "text"
    assert decode_mom("<p>Raj - working</p>").text == "Raj - working"


# ---------------------------------------------------------------- rules on the Teams format
def test_rules_on_teams_export() -> None:
    m = P.parse(teams_export(TEAMS_HTML), project=project(), file_name="TST-mom-02-Nov-2026.txt", source_ref="r")
    assert m.meeting_date == date(2026, 11, 2)
    assert m.conducted is True
    assert m.attendance_of("kalai") is AttendanceStatus.MISSED_STANDUP  # explicit "Missed" wins
    assert m.attendance_of("raj") is AttendanceStatus.PARTIAL_LEAVE
    srini = m.update_of("srini")
    assert srini is not None and srini.blocker and "397" in srini.item_refs and "1374" in srini.item_refs
    assert not any("Appreciations" in w for w in m.warnings)
    assert m.extractor == P.label


def test_statements_are_sentences_attributed_to_people() -> None:
    html = TEAMS_HTML.replace(
        "</li></ul>",
        "</li></ul>\n<p>Coding and developer testing for story #1380 have been completed</p>",
    )
    m = P.parse(teams_export(html), project=project(), file_name="TST-mom-02-Nov-2026.txt", source_ref="r")
    texts = {(s.resource_key, s.text) for s in m.statements}
    assert ("kalai", "No response has been received for the clarification email yet.") in texts
    assert ("srini", "#397 on hold due to client requirement clarification") in texts
    continuation = next(s for s in m.statements if "#1380" in s.text)
    assert continuation.resource_key == "kalai" and continuation.item_refs == ("1380",)
    assert not any("Mode" in s.text or "Standup Summary" in s.text or "Time:" in s.text for s in m.statements)


def test_file_date_wins_and_small_mismatch_is_reported() -> None:
    m = P.parse(teams_export(TEAMS_HTML), project=project(), file_name="TST-mom-03-Nov-2026.txt", source_ref="r")
    assert m.meeting_date == date(2026, 11, 3)
    assert any("minutes say 02 Nov 2026" in w for w in m.warnings)


def test_stale_copy_is_rejected() -> None:
    with pytest.raises(StaleSourceError):
        P.parse(teams_export(TEAMS_HTML), project=project(), file_name="TST-mom-20-Nov-2026", source_ref="r")


def test_date_from_content_or_timestamp_when_name_has_none() -> None:
    m = P.parse(teams_export(TEAMS_HTML), project=project(), file_name="standup.txt", source_ref="r")
    assert m.meeting_date == date(2026, 11, 2)
    no_date = teams_export("<p>Raj - working</p>", created="2026-10-30T10:00:00Z")
    assert P.parse(no_date, project=project(), file_name="x.txt", source_ref="r").meeting_date == date(2026, 10, 30)


# ---------------------------------------------------------------- other formats (regression)
TEMPLATE = """Date: 2025-03-07
Absent: Raj (PTO), Srini
Updates:
- Kalai | Today: #47879 | Blocker: Waiting on DB access
Action Items:
- Share revised ETA for #47880 | Owner: Srini | Due: 2025-03-10
- [x] Raise access ticket | Owner: Kalai | Due: 2025-03-06
Decisions:
- Hotfix released Friday
"""


def test_template_format() -> None:
    m = P.parse(TEMPLATE, project=project(), file_name="mom.txt", source_ref="r")
    assert m.meeting_date == date(2025, 3, 7)
    assert m.attendance_of("raj") is AttendanceStatus.ON_LEAVE
    assert m.attendance_of("srini") is AttendanceStatus.ABSENT
    assert m.update_of("kalai").blocker == "Waiting on DB access"  # type: ignore[union-attr]
    action = next(a for a in m.action_items if "ETA" in a.text)
    assert action.owner_key == "srini" and action.due == date(2025, 3, 10)
    assert next(a for a in m.action_items if "access ticket" in a.text).is_closed


def test_sentence_format_from_spec() -> None:
    text = ("Raj absent today. Kalai completed payment API. Srini blocked on database access. "
            "Payment integration pending from Raj.")
    m = P.parse(text, project=project(), file_name="2025_03_07.txt", source_ref="r")
    assert m.attendance_of("raj") is AttendanceStatus.ABSENT
    assert m.update_of("srini").blocker == "blocked on database access"  # type: ignore[union-attr]
    assert m.action_items[0].owner_key == "raj"


def test_unmentioned_people_are_not_absent_and_secrets_dropped() -> None:
    text = "1.Raj - working on #1\nGL7K2pZibrZXx9gAJ0afTdyfOugnHWB0FIkrJsxvzfdvOGwmfE8lJQQJ99BCACAAAAAdp\n"
    m = P.parse(text, project=project(), file_name="2025-03-07.txt", source_ref="r")
    assert m.attendance_of("srini") is AttendanceStatus.NOT_MENTIONED
    assert any("secrets" in w for w in m.warnings)


def test_meeting_date_required() -> None:
    with pytest.raises(SourceParseError):
        P.parse("1.Raj - working", project=project(), file_name="standup.txt", source_ref="r")


@pytest.mark.parametrize(
    ("name", "expected"),
    [("2025-03-07.txt", date(2025, 3, 7)), ("MOM_07-03-2025.txt", date(2025, 3, 7)),
     ("standup 20250307.txt", date(2025, 3, 7)), ("MCS-mom-03-Nov-2026.txt", date(2026, 11, 3)),
     ("BOH Wave-mom-30-Oct-2026", date(2026, 10, 30)), ("x.txt", None)],
)
def test_dates_from_file_names(name: str, expected: date | None) -> None:
    assert meeting_date_from_name(name) == expected


# ---------------------------------------------------------------- standalone-name layout (rules-v4+)
STANDALONE = """Date: 2026-11-04
Mode - Teams
Today's Task Details
Raj Kumar
- GGO-15397 - Continue analysis of the payment screen
- Waiting for client clarification on #1374
Kalai:
- Tested GGO-15312 in TST.
- Working on #1380
Permissions - Srini (2 hrs)
"""


def test_standalone_name_layout_with_bulleted_tasks() -> None:
    m = P.parse(STANDALONE, project=project(), file_name="TST-mom-04-Nov-2026.txt", source_ref="r")
    assert m.meeting_date == date(2026, 11, 4)
    assert m.attendance_of("raj") is AttendanceStatus.PRESENT
    assert m.attendance_of("kalai") is AttendanceStatus.PRESENT
    assert m.attendance_of("srini") is AttendanceStatus.PARTIAL_LEAVE  # permission = partial leave
    raj = m.update_of("raj")
    assert raj is not None and "Continue analysis" in raj.text
    assert raj.blocker is not None and raj.blocker.startswith("Waiting for client clarification")
    assert {"GGO-15397", "1374"} <= set(raj.item_refs)
    kalai = m.update_of("kalai")
    assert kalai is not None and {"GGO-15312", "1380"} <= set(kalai.item_refs)
    assert ("kalai", "Tested GGO-15312 in TST.") in {(s.resource_key, s.text) for s in m.statements}
    assert not any("Tested" in w or "GGO" in w for w in m.warnings)
    assert m.confidence >= 0.85


def test_standalone_line_must_be_a_roster_name() -> None:
    text = "Date: 2026-11-04\nRandom Heading\n- some task without owner\n"
    m = P.parse(text, project=project(), file_name="x.txt", source_ref="r")
    assert m.updates == () and all(a.status is not AttendanceStatus.PRESENT for a in m.attendance)


def test_candidate_names_from_task_section() -> None:
    text = """Standup Summary
Appreciations - Nil
Mode - Teams
Today's Task Details
- Florina - Working on GGO-15400
Ganesh Ram
- Tested GGO-15312 in TST.
- Tested GGO-15313 in TST.
- Verified GGO-15314 - all good
"""
    names = P.candidate_names(text)
    assert names == ["Florina", "Ganesh Ram"]
    assert "Tested GGO" not in names  # regression: "-" before digits is not a name separator


def test_candidate_names_regression_tested_ggo() -> None:
    text = "Today's Task Details\n- Tested GGO-15312 in TST.\n- Tested GGO-15312 in TST.\n"
    assert P.candidate_names(text) == []


def test_candidate_names_need_a_task_section() -> None:
    assert P.candidate_names("- Florina - Working on GGO-15400\nGanesh Ram\n") == []
