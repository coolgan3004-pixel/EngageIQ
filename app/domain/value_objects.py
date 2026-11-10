from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from app.domain.enums import SourceKind

_MAX_SCAN_DAYS = 3660


@dataclass(frozen=True)
class WorkingCalendar:
    """Project-specific working calendar. Weekdays use Python numbering (Mon=0)."""

    working_weekdays: frozenset[int] = frozenset({0, 1, 2, 3, 4})
    holidays: frozenset[date] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        if not self.working_weekdays:
            raise ValueError("A calendar needs at least one working weekday")
        if any(d < 0 or d > 6 for d in self.working_weekdays):
            raise ValueError("Weekdays must be between 0 (Mon) and 6 (Sun)")

    def is_working_day(self, day: date) -> bool:
        return day.weekday() in self.working_weekdays and day not in self.holidays

    def working_days(self, start: date, end: date) -> list[date]:
        """Working days in the inclusive range [start, end]."""
        if end < start:
            return []
        days: list[date] = []
        current = start
        while current <= end:
            if self.is_working_day(current):
                days.append(current)
            current += timedelta(days=1)
        return days

    def count_working_days(self, start: date, end: date) -> int:
        return len(self.working_days(start, end))

    def working_days_after(self, start: date, end: date) -> int:
        """Working days strictly after ``start`` up to and including ``end``."""
        return self.count_working_days(start + timedelta(days=1), end)

    def previous_working_days(self, end: date, count: int) -> list[date]:
        """Up to ``count`` working days ending at ``end`` (inclusive), most recent first."""
        result: list[date] = []
        current = end
        scanned = 0
        while len(result) < count and scanned < _MAX_SCAN_DAYS:
            if self.is_working_day(current):
                result.append(current)
            current -= timedelta(days=1)
            scanned += 1
        return result

    def add_working_days(self, start: date, count: int) -> date:
        """``count`` = 0 returns ``start`` if it is a working day, else the next one."""
        current = start
        scanned = 0
        while not self.is_working_day(current) and scanned < _MAX_SCAN_DAYS:
            current += timedelta(days=1)
            scanned += 1
        remaining = count
        while remaining > 0 and scanned < _MAX_SCAN_DAYS:
            current += timedelta(days=1)
            scanned += 1
            if self.is_working_day(current):
                remaining -= 1
        return current

    def latest_working_day_on_or_before(self, day: date) -> date:
        found = self.previous_working_days(day, 1)
        return found[0] if found else day


@dataclass(frozen=True)
class Evidence:
    """A verifiable fact supporting a finding, with a pointer to its source."""

    source: SourceKind
    summary: str
    reference: str | None = None
    observed_on: date | None = None
