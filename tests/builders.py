"""Shared test builders. Mock data here is for isolated tests only - never shown as live data."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import openpyxl

from app.domain.entities import (
    AttendanceEntry,
    Project,
    Resource,
    Sprint,
    StandupMeeting,
    StandupUpdate,
    WorkItem,
)
from app.domain.enums import AttendanceStatus, SourceKind, WorkItemType, WorkState
from app.domain.rules.base import RuleContext, RuleSettings
from app.domain.enums import Priority
from app.domain.value_objects import WorkingCalendar

CAL = WorkingCalendar()


def project(**overrides: object) -> Project:
    base = Project(
        code="TST",
        name="Test Project",
        account="GP",
        calendar=CAL,
        timezone="UTC",
        contacts={"project_lead": "Priya", "tech_lead": "Tom"},
        resources=(
            Resource("raj", "Raj Kumar", aliases=("Raj",)),
            Resource("kalai", "Kalaivani V", aliases=("Kalai",)),
            Resource("srini", "Srinivasu P", aliases=("Srini",)),
        ),
        capacity_points_per_person=10,
    )
    return replace(base, **overrides)  # type: ignore[arg-type]


def sprint(key: str = "s6", start: date = date(2025, 3, 3), end: date = date(2025, 3, 14), **kw: object) -> Sprint:
    return Sprint(key=key, name=key.upper(), start=start, end=end, **kw)  # type: ignore[arg-type]


def item(item_id: str, state: WorkState = WorkState.IN_PROGRESS, points: float = 5, **kw: object) -> WorkItem:
    values: dict[str, object] = dict(
        item_id=item_id,
        title=f"Story {item_id}",
        item_type=WorkItemType.STORY,
        status=state.value,
        state=state,
        sprint_key="s6",
        points=points,
        assignees=("raj",),
    )
    values.update(kw)
    return WorkItem(**values)  # type: ignore[arg-type]


def standup(day: date, absent: Iterable[str] = (), leave: Iterable[str] = (), present: Iterable[str] = (),
            blockers: dict[str, str] | None = None) -> StandupMeeting:
    attendance = [AttendanceEntry(k, k, AttendanceStatus.ABSENT) for k in absent]
    attendance += [AttendanceEntry(k, k, AttendanceStatus.ON_LEAVE) for k in leave]
    attendance += [AttendanceEntry(k, k, AttendanceStatus.PRESENT) for k in present]
    updates = [
        StandupUpdate(k, k, f"working; {b}", b) for k, b in (blockers or {}).items()
    ]
    return StandupMeeting(day, f"{day}.txt", attendance=tuple(attendance), updates=tuple(updates))


def ctx(today: date, *, sources: Iterable[SourceKind] = (SourceKind.SPRINT_METRICS, SourceKind.MOM),
        **kw: object) -> RuleContext:
    values: dict[str, object] = dict(
        project=project(), today=today, available_sources=frozenset(sources)
    )
    values.update(kw)
    return RuleContext(**values)  # type: ignore[arg-type]


def settings(rule_id: str, priority: Priority = Priority.P2, **params: object) -> RuleSettings:
    return RuleSettings(rule_id=rule_id, enabled=True, priority=priority, params=params)


class FakeClock:
    def __init__(self, today: date) -> None:
        self.current = today

    @property
    def is_simulated(self) -> bool:
        return True

    def today(self) -> date:
        return self.current

    def today_for(self, project: Project) -> date:
        return self.current

    def now(self) -> datetime:
        return datetime(self.current.year, self.current.month, self.current.day, 8, 0).astimezone()


def write_workbook(path: Path) -> Path:
    """Workbook mirroring the real MCS layout and its quirks (#N/A cells, '25 (9+16)', Stretch)."""
    wb = openpyxl.Workbook()
    dash = wb.active
    assert dash is not None
    dash.title = "Dashboard"
    dash.append(["Current Sprint", "#N/A", "Current Sprint Sheet", "#N/A", "Users", "x@y.com"])
    dash.append(["Sprint Type", "Sprint #", "Sprint Start Date", "Sprint End Date", "Assigned", "Completed",
                 "Story points introduced/removed", "Accomplishments", "Remarks",
                 "Retro Points\n(Internal & External)", "Data sanity\nAudit Status", "AuditDate"])
    dash.append(["#N/A", "TST 25 Sprint 4", datetime(2025, 2, 17), datetime(2025, 2, 28), "20", "12",
                 "Nil", "", "Carry over", "", "Done", None])
    dash.append(["#N/A", "TST 25 - Sprint 5", datetime(2025, 3, 3), datetime(2025, 3, 14), "25\n(9 +16)", "15",
                 "moved 2 tasks (6SP)", "", "", "", None, None])
    header = ["S.No", "Application Name", "Sprint Start Date", "Sprint End Date", "Sprint ", "Developer",
              "Story ID/Defect ID", "Description", "Status", "Estimated(hrs/sp)", "Actual(hrs/sp)"]
    s4 = wb.create_sheet("TST 25 Sprint 4-Status")
    s4.append(header)
    s4.append([1, "TST", datetime(2025, 2, 17), datetime(2025, 2, 28), "TST 25 Sprint  4", "Raj", 100, "Login", "Story Being Developed", 5, None])
    s4.append([2, "TST", "#NAME?", "#N/A", "TST 25 Sprint  4", "Kalai", 101, "Logout", "Story Completed", 3, 3])
    s5 = wb.create_sheet("TST 25 Sprint 5-Status ")
    s5.append(header)
    s5.append([1, "TST", datetime(2025, 3, 3), datetime(2025, 3, 14), "TST 25 Sprint  5", "Raj", 100, "Login", "Story Being Tested", 5, None])
    s5.append([2, "TST", "#NAME?", "#N/A", "TST 25 Sprint  5", "Srini / Kalai", 102.0, "Reports", "Story Approved", 8, None])
    s5.append([3, "TST", "#NAME?", "#N/A", "TST 25 Sprint  5 Stretch", "Mystery Person", 103, "Extra", "Weird Status", 2, None])
    d5 = wb.create_sheet("TST 25 Sprint 5-Defects")
    d5.append(["S.No", "Sprint #", "Story/Defect ID", "Parent Story", "Developer", "Issue Type",
               "Issue Description ", "Priority", "Defect Source", "Type", "Status", "Root Cause Category"])
    d5.append([None, "TST 25 Sprint  5", 900, 100, "Raj", "Defect", "Crash", "Major", "Manual", "External", "Defect Being Fixed", "QA"])
    old = wb.create_sheet("TST 24 Sprint 9-Status_Old")
    old.append(header)
    old.append([1, "TST", None, None, "x", "Raj", 555, "ignored", "Closed", 1, 1])
    wb.save(path)
    return path
