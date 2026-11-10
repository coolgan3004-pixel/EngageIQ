from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.domain.entities import Project


class SystemClock:
    """Project-timezone-aware clock with an optional simulated date for demos/backtests."""

    def __init__(self, simulated_today: date | None = None, default_timezone: str = "UTC") -> None:
        self._simulated = simulated_today
        self._default_tz = default_timezone

    @property
    def is_simulated(self) -> bool:
        return self._simulated is not None

    def now(self) -> datetime:
        return datetime.now().astimezone()

    def today(self) -> date:
        if self._simulated is not None:
            return self._simulated
        return datetime.now(_zone(self._default_tz)).date()

    def today_for(self, project: Project) -> date:
        if self._simulated is not None:
            return self._simulated
        return datetime.now(_zone(project.timezone)).date()


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")
