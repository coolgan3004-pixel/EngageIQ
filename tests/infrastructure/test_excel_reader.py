from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import openpyxl
import pytest

from app.application.dto import MetricsWorkbookConfig, SprintMetricsData, StatusMapping, classify_status
from app.domain.enums import SourceKind, WorkItemType, WorkState
from app.infrastructure.config.portfolio import build_status_mapping
from app.infrastructure.excel.metrics_reader import (
    ExcelSprintMetricsReader,
    clean,
    parse_leave_entries,
    parse_remark_counters,
    sprint_key,
    to_points,
)
from tests.builders import project, write_workbook


def test_point_parsing_handles_real_formats() -> None:
    assert to_points("25\n(9 +16)") == 25
    assert to_points("     22 \n (17 +5)") == 22
    assert to_points("1+8+8") == 17
    assert to_points("Nil") == 0
    assert to_points(" 45689 and 45690 tasks has been moved to the next sprint (6SP)") == 6
    assert to_points("New ACs were added for #45900 - 1SP") == 1
    assert to_points("#N/A") is None
    assert to_points(5) == 5


def test_excel_errors_and_sprint_keys() -> None:
    assert clean("#N/A") is None and clean("#NAME?") is None and clean("  ") is None
    assert sprint_key("MCS 24 - Sprint 22") == sprint_key("MCS 24 Sprint 22")
    assert sprint_key("MCS 25 Sprint  5 Stretch") == "mcs 25 sprint 5"


def test_reads_workbook_layout(tmp_path: Path) -> None:
    path = write_workbook(tmp_path / "metrics.xlsx")
    data = ExcelSprintMetricsReader().read(
        path.read_bytes(), config=MetricsWorkbookConfig(str(path)), mapping=build_status_mapping(),
        project=project(), reference="metrics.xlsx",
    )
    sprints = {s.key: s for s in data.sprints}
    assert set(sprints) == {"tst 25 sprint 4", "tst 25 sprint 5"}  # _Old sheet ignored
    s5 = sprints["tst 25 sprint 5"]
    assert (s5.start, s5.end, s5.committed_points, s5.completed_points) == (
        date(2025, 3, 3), date(2025, 3, 14), 25, 15
    )
    assert s5.scope_change_points == 6
    assert sprints["tst 25 sprint 4"].audit_status == "Done"
    assert s5.source is SourceKind.SPRINT_METRICS

    items = {(i.sprint_key, i.item_id): i for i in data.items}
    shared = items[("tst 25 sprint 5", "102")]
    assert shared.assignees == ("srini", "kalai")
    assert shared.state is WorkState.NOT_STARTED
    stretch = items[("tst 25 sprint 5", "103")]
    assert stretch.is_stretch and stretch.state is WorkState.UNKNOWN
    defect = items[("tst 25 sprint 5", "900")]
    assert defect.item_type is WorkItemType.DEFECT and defect.is_external
    # Unknown people are collected for the auto-roster instead of being reported as warnings.
    assert "Mystery Person" in data.people_seen
    assert items[("tst 25 sprint 5", "103")].assignees == ("Mystery Person",)
    assert any("Weird Status" in w for w in data.warnings)
    history = [m for m in data.memberships if m.item_id == "100"]
    assert {m.sprint_key for m in history} == {"tst 25 sprint 4", "tst 25 sprint 5"}


# ---------------------------------------------------------------- workbook v2 (remarks, leave, QA, PR/CRC)
def test_remark_counters() -> None:
    text = ("Peer CRC: 0 | Onsite CRC: 2 | Client CRC: 3 | Bouncebacks: 1 | Internal Defects: 4 | "
            "External Defects: 1 | Development ticket carry forwarded - 2")
    assert parse_remark_counters(text) == {
        "peer_crc": 0, "onsite_crc": 2, "client_crc": 3, "bouncebacks": 1, "internal_defects": 4,
        "external_defects": 1, "carry_forward": 2,
    }
    assert parse_remark_counters("Peer CRC: 5\nBounce backs - 2") == {"peer_crc": 5, "bouncebacks": 2}
    assert parse_remark_counters("Carry over") == {}
    assert parse_remark_counters(None) == {}


def test_leave_entries() -> None:
    assert parse_leave_entries("Hari -  | Srini- | Florina - 1 | Ganesh - 0.5") == {"Florina": 1.0, "Ganesh": 0.5}
    assert parse_leave_entries("Raj Kumar - 2\nKalai - 0") == {"Raj Kumar": 2.0}
    assert parse_leave_entries(None) == {}


@pytest.mark.parametrize(
    ("raw", "state"),
    [("Being Developed", WorkState.IN_PROGRESS), ("Verfiy", WorkState.IN_TESTING),
     ("Ready for test", WorkState.IN_TESTING), ("PR raised", WorkState.IN_REVIEW),
     ("Not Started [Carried to next sprint]", WorkState.NOT_STARTED), ("Delivered to client", WorkState.DONE),
     ("Defect Rejected", WorkState.DONE), ("On Hold", WorkState.IN_PROGRESS), ("Banana", WorkState.UNKNOWN)],
)
def test_classify_status_keyword_fallback(raw: str, state: WorkState) -> None:
    assert classify_status(raw) is state


def test_status_mapping_exact_first_then_keywords() -> None:
    mapping = build_status_mapping({"done": ["Shipped"], "in_testing": ["Story Approved"]})
    assert mapping.state_of("  shipped ") is WorkState.DONE
    assert mapping.state_of("Story Approved") is WorkState.IN_TESTING  # override beats default
    assert mapping.state_of("Story Being Tested") is WorkState.IN_TESTING
    assert mapping.state_of("Analysis in progess") is WorkState.IN_PROGRESS  # typo -> keyword
    assert mapping.state_of(None) is WorkState.UNKNOWN and not mapping.is_known("Banana")
    assert StatusMapping({}).state_of("Closed") is WorkState.DONE


def _sheet(wb: openpyxl.Workbook, title: str, *rows: list[object]) -> None:
    ws = wb.create_sheet(title)
    for row in rows:
        ws.append(row)


QA_HEADER = ["Sprint ID", "Sprint Start Date", "Sprint End Date", "Defects Raised", "Defects Rejected / Bounced",
             "Valid Defects", "P1", "P2", "Test Cases Executed"]


def write_v2_workbook(path: Path) -> Path:
    wb = openpyxl.Workbook()
    dash = wb.active
    assert dash is not None
    dash.title = "Dashboard"
    dash.append(["Current Sprint", "TST Sprint 6", None, "Users", "raj.kumar@corp.com; Kalaivani.V@corp.com"])
    dash.append(["Sprint #", "Sprint Start Date", "Sprint End Date", "Assigned", "Completed", "Remarks",
                 "Unplanned Leaves", "Planned Leave", "Data sanity\nAudit Status"])
    dash.append(["TST Sprint 5", datetime(2025, 2, 17), datetime(2025, 2, 28), 20, 18,
                 "Peer CRC: 1 | Onsite CRC: 0 | Client CRC: 0 | Bouncebacks: 0 | Internal Defects: 2 | "
                 "External Defects: 0", "Raj - 1 | Kalai - ", 2, "Done"])
    dash.append(["TST Sprint 6", datetime(2025, 3, 3), datetime(2025, 3, 14), 25, None,
                 "Peer CRC: 4\nOnsite CRC: 2\nClient CRC: 1\nBouncebacks: 3\nInternal Defects: 1\nExternal Defects: 1",
                 "Raj - 1 | Srini - 0.5", None, None])
    # lower-case suffix and an "Estimated(sp) ..." header matched by prefix
    _sheet(wb, "TST Sprint 5-status",
           ["S.No", "Sprint", "Developer", "Story ID", "Description", "Status", "Estimated(sp)\n(Dev + QA)"],
           [1, "TST Sprint 5", "Raj", 100, "Login", "Story Completed", 5])
    # sheet named differently from the Dashboard sprint: joined by its dates
    _sheet(wb, "Kaleida S6-Status",
           ["Story ID/Defect ID", "Sprint Start Date", "Sprint End Date", "Developer", "Description", "Status",
            "Estimated(sp)", "Internal Peer Code Review Comments, if any", "Code Review Comments, if any",
            "PR Created Date", "PR Approved Date"],
           [200, datetime(2025, 3, 3), datetime(2025, 3, 14), "Raj", "Search", "Being Developed", 8,
            "Fix naming", "NA", datetime(2025, 3, 4), datetime(2025, 3, 6)],
           [201, datetime(2025, 3, 3), datetime(2025, 3, 14), "Kalai", "Filters", "Verfiy", 5, None,
            "Use constants", datetime(2025, 3, 5), None],
           [202, datetime(2025, 3, 3), datetime(2025, 3, 14), "Srini", "Export",
            "Not Started [Carried to next sprint]", 3, "no", None, None, None])
    _sheet(wb, "Kaleida S6-Defect",
           ["Story/Defect ID", "Developer", "Issue Type", "Issue Description", "Priority", "Type", "Status"],
           [900, "Raj", "Defect", "Crash on save", "Major", "External", "Defect Being Fixed"])
    _sheet(wb, "Sprint QA Capture", QA_HEADER,
           ["S6", datetime(2025, 3, 3), datetime(2025, 3, 14), 7, 2, 5, 1, 2, 40])
    wb.save(path)
    return path


def read_v2(tmp_path: Path, qa_content: bytes | None = None) -> SprintMetricsData:
    path = write_v2_workbook(tmp_path / "TST - Sprint Metrics.xlsx")
    return ExcelSprintMetricsReader().read(
        path.read_bytes(), config=MetricsWorkbookConfig(str(path)), mapping=build_status_mapping(),
        project=project(), reference=path.name, qa_content=qa_content,
    )


def test_v2_dashboard_remarks_leave_and_users(tmp_path: Path) -> None:
    data = read_v2(tmp_path)
    assert data.team_emails == ("raj.kumar@corp.com", "kalaivani.v@corp.com")
    assert data.current_sprint_name == "TST Sprint 6"
    sprints = {s.key: s for s in data.sprints}
    assert set(sprints) == {"tst sprint 5", "tst sprint 6"}  # "Kaleida S6" merged by dates
    s5, s6 = sprints["tst sprint 5"], sprints["tst sprint 6"]
    assert s5.unplanned_leave_days == {"Raj": 1.0} and s5.planned_leave_days == 2 and s5.audit_status == "Done"
    assert s6.unplanned_leave_days == {"Raj": 1.0, "Srini": 0.5}
    q = s6.quality
    assert q is not None
    assert (q.peer_crc, q.onsite_crc, q.client_crc, q.total_crc) == (4, 2, 1, 7)
    assert (q.bouncebacks, q.internal_defects, q.external_defects) == (3, 1, 1)
    assert {"Raj", "Kalai", "Srini"} <= set(data.people_seen)


def test_v2_status_sheets_suffix_points_crc_and_pr_dates(tmp_path: Path) -> None:
    data = read_v2(tmp_path)
    items = {i.item_id: i for i in data.items}
    login = items["100"]
    assert login.sprint_key == "tst sprint 5" and login.points == 5 and login.state is WorkState.DONE
    search, filters, export = items["200"], items["201"], items["202"]
    assert {i.sprint_key for i in (search, filters, export)} == {"tst sprint 6"}
    assert (search.points, filters.points, export.points) == (8, 5, 3)
    assert search.state is WorkState.IN_PROGRESS and filters.state is WorkState.IN_TESTING
    assert export.state is WorkState.NOT_STARTED
    assert (search.crc_comments, filters.crc_comments, export.crc_comments) == (1, 1, 0)
    assert search.review_days == 2 and filters.review_days is None
    assert search.assignees == ("raj",)
    defect = items["900"]
    assert defect.item_type is WorkItemType.DEFECT and defect.is_external and defect.sprint_key == "tst sprint 6"
    assert {m.sprint_key for m in data.memberships if m.item_id in ("200", "900")} == {"tst sprint 6"}
    assert not any("unmapped status" in w for w in data.warnings)


def test_v2_qa_capture_in_workbook_and_separate_file(tmp_path: Path) -> None:
    sprints = {s.key: s for s in read_v2(tmp_path).sprints}
    q6 = sprints["tst sprint 6"].quality
    assert q6 is not None
    assert (q6.qa_defects_raised, q6.qa_defects_rejected, q6.qa_valid_defects) == (7, 2, 5)
    assert (q6.qa_p1, q6.qa_p2, q6.test_cases_executed) == (1, 2, 40)
    assert q6.bouncebacks == 3  # remarks counters kept alongside QA numbers

    qa = openpyxl.Workbook()
    assert qa.active is not None
    qa.active.title = "Sprint QA Capture"
    qa.active.append(QA_HEADER)
    qa.active.append(["S5", None, datetime(2025, 2, 28), 3, 1, 2, 0, 1, 25])  # matched by end date
    qa.active.append(["S0", datetime(2024, 1, 1), datetime(2024, 1, 12), 9, 9, 9, 9, 9, 9])  # unknown sprint
    qa_path = tmp_path / "TST_QA_Sprint_Metrics_Capture.xlsx"
    qa.save(qa_path)
    sprints = {s.key: s for s in read_v2(tmp_path, qa_path.read_bytes()).sprints}
    q5 = sprints["tst sprint 5"].quality
    assert q5 is not None and (q5.qa_defects_raised, q5.qa_defects_rejected, q5.test_cases_executed) == (3, 1, 25)
    assert q5.internal_defects == 2


def test_unreadable_qa_workbook_is_a_warning_not_a_failure(tmp_path: Path) -> None:
    data = read_v2(tmp_path, b"not an xlsx")
    assert any("QA capture workbook unreadable" in w for w in data.warnings)
    assert len(data.sprints) == 2
