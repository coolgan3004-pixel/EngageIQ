from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any, ClassVar

from app.domain.entities import (
    ActionItem,
    Project,
    Sprint,
    SprintMembership,
    StandupMeeting,
    WorkItem,
)
from app.domain.enums import Priority, SourceKind, WorkItemType
from app.domain.scorecard import Scorecard, Track
from app.domain.value_objects import Evidence, WorkingCalendar


@dataclass(frozen=True)
class RuleSettings:
    """Effective settings after merging global YAML thresholds with project overrides."""

    rule_id: str
    enabled: bool
    priority: Priority
    version: str = "1.0"
    params: Mapping[str, Any] = field(default_factory=dict)

    def number(self, name: str, default: float) -> float:
        value = self.params.get(name, default)
        return float(value)

    def integer(self, name: str, default: int) -> int:
        return int(self.params.get(name, default))

    def flag(self, name: str, default: bool) -> bool:
        return bool(self.params.get(name, default))

    def priority_param(self, name: str, default: Priority) -> Priority:
        value = self.params.get(name)
        return default if value is None else Priority.parse(value)


@dataclass(frozen=True)
class RulePolicy:
    """Management policy: whom to contact, what to ask, and how fast to respond."""

    contact_role: str = "project_lead"
    action: str = "Review with the project lead."
    questions: tuple[str, ...] = ()
    respond_within_working_days: int = 1


@dataclass(frozen=True)
class Finding:
    """Raw output of a rule. ``subject`` must be stable across days to avoid duplicates."""

    subject: str
    title: str
    detail: str
    evidence: tuple[Evidence, ...]
    metrics: Mapping[str, Any] = field(default_factory=dict)
    severity: float = 0.0
    priority: Priority | None = None
    track: Track | None = None


@dataclass(frozen=True)
class RuleContext:
    project: Project
    today: date
    available_sources: frozenset[SourceKind]
    sprints: tuple[Sprint, ...] = ()
    current_sprint: Sprint | None = None
    current_items: tuple[WorkItem, ...] = ()
    memberships: tuple[SprintMembership, ...] = ()
    standups: tuple[StandupMeeting, ...] = ()
    action_items: tuple[ActionItem, ...] = ()
    scorecard: Scorecard | None = None

    @property
    def calendar(self) -> WorkingCalendar:
        return self.project.calendar

    def committed_items(self) -> list[WorkItem]:
        return [
            i
            for i in self.current_items
            if not i.is_stretch and i.item_type is not WorkItemType.DEFECT
        ]

    def defects(self) -> list[WorkItem]:
        return [i for i in self.current_items if i.item_type is WorkItemType.DEFECT]

    def sprint_total_working_days(self) -> int:
        sprint = self.current_sprint
        if sprint is None or sprint.start is None or sprint.end is None:
            return 0
        return self.calendar.count_working_days(sprint.start, sprint.end)

    def sprint_elapsed_working_days(self) -> int:
        sprint = self.current_sprint
        if sprint is None or sprint.start is None or sprint.end is None:
            return 0
        return self.calendar.count_working_days(sprint.start, min(self.today, sprint.end))

    def sprint_remaining_working_days(self) -> int:
        sprint = self.current_sprint
        if sprint is None or sprint.end is None:
            return 0
        return self.calendar.working_days_after(self.today, sprint.end)

    def standups_by_date(self) -> dict[date, StandupMeeting]:
        by_date: dict[date, StandupMeeting] = {}
        for meeting in sorted(self.standups, key=lambda m: m.meeting_date):
            by_date[meeting.meeting_date] = meeting
        return by_date

    def latest_standup_date(self) -> date | None:
        dates = [m.meeting_date for m in self.standups if m.meeting_date <= self.today]
        return max(dates) if dates else None

    def consecutive_standup_streak(
        self,
        predicate: Callable[[StandupMeeting], bool],
        *,
        max_staleness_working_days: int = 2,
        lookback: int = 30,
    ) -> list[StandupMeeting]:
        """Consecutive working-day standups (most recent first) where ``predicate`` holds.

        Starts at the latest standup on or before today. A working day with no MOM breaks the
        streak: missing information is never treated as evidence.
        """
        latest = self.latest_standup_date()
        if latest is None:
            return []
        if self.calendar.working_days_after(latest, self.today) > max_staleness_working_days:
            return []
        by_date = self.standups_by_date()
        streak: list[StandupMeeting] = []
        for day in self.calendar.previous_working_days(latest, lookback):
            meeting = by_date.get(day)
            if meeting is None or not predicate(meeting):
                break
            streak.append(meeting)
        return streak


class Rule(ABC):
    rule_id: ClassVar[str]
    name: ClassVar[str]
    category: ClassVar[str]
    description: ClassVar[str]
    requires_any: ClassVar[frozenset[SourceKind]]
    track: ClassVar[Track] = Track.COMMITMENT

    def can_run(self, ctx: RuleContext) -> bool:
        return bool(self.requires_any & ctx.available_sources)

    @abstractmethod
    def evaluate(self, ctx: RuleContext, settings: RuleSettings) -> list[Finding]:
        """Return findings. Must be deterministic and must not fabricate missing data."""


def fmt_points(value: float | None) -> str:
    if value is None:
        return "?"
    return f"{value:g}"


def item_label(item: WorkItem) -> str:
    title = item.title if len(item.title) <= 70 else item.title[:67] + "..."
    return f"#{item.item_id} {title}"
