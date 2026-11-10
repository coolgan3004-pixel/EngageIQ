from __future__ import annotations

import logging
from datetime import timedelta

from app.application.dto import TodayView
from app.application.interfaces import (
    IClock,
    IHistoryRepository,
    IProblemRepository,
    IProjectCatalog,
    ISyncRunRepository,
)
from app.domain.enums import IN_HAND_STATUSES, Priority, ProblemStatus
from app.domain.problem import Problem

logger = logging.getLogger(__name__)


def _sort_key(problem: Problem) -> tuple[int, object, float]:
    return (int(problem.priority), problem.due_on, -problem.severity)


class GetTodayViewUseCase:
    """Builds the engagement manager's landing page: only what needs attention today."""

    def __init__(
        self,
        *,
        history: IHistoryRepository,
        problems: IProblemRepository,
        runs: ISyncRunRepository,
        clock: IClock,
        catalog: IProjectCatalog | None = None,
        resolved_window_days: int = 7,
    ) -> None:
        self._history = history
        self._problems = problems
        self._runs = runs
        self._clock = clock
        self._catalog = catalog
        self._resolved_window = resolved_window_days

    def _active_codes(self) -> frozenset[str] | None:
        """Projects currently discovered; archived/renamed folders drop off. None = don't filter."""
        if self._catalog is None:
            return None
        try:
            codes = frozenset(s.project.code for s in self._catalog.load())
        except Exception:  # OneDrive unreachable: show the last known portfolio rather than nothing
            logger.warning("Project catalog unavailable; showing all stored projects", exc_info=True)
            return None
        return codes or None

    def execute(self, project_code: str | None = None) -> TodayView:
        active = self._active_codes()
        summaries = [
            s
            for s in self._history.latest_summaries()
            if (project_code is None or s.code == project_code) and (active is None or s.code in active)
        ]
        as_of = {s.code: s.as_of for s in summaries}
        today = max(as_of.values(), default=self._clock.today())
        act_now: list[Problem] = []
        attention: list[Problem] = []
        follow_ups: list[Problem] = []
        in_hand: list[Problem] = []
        fyi: list[Problem] = []
        for problem in self._problems.list_unresolved(project_code):
            if active is not None and problem.project_code not in active:
                continue
            day = as_of.get(problem.project_code, today)
            if not problem.needs_attention(day):
                in_hand.append(problem)
            elif problem.status in IN_HAND_STATUSES | {ProblemStatus.DEFERRED} and not problem.worsened:
                follow_ups.append(problem)
            elif problem.priority is Priority.P1:
                act_now.append(problem)
            elif problem.priority is Priority.P2:
                attention.append(problem)
            else:
                fyi.append(problem)
        resolved = [
            p
            for p in self._problems.list_resolved_since(today - timedelta(days=self._resolved_window))
            if (project_code is None or p.project_code == project_code)
            and (active is None or p.project_code in active)
        ]
        return TodayView(
            today=today,
            projects=tuple(sorted(summaries, key=lambda s: s.code)),
            act_now=tuple(sorted(act_now, key=_sort_key)),
            attention=tuple(sorted(attention, key=_sort_key)),
            follow_ups=tuple(sorted(follow_ups, key=_sort_key)),
            in_hand=tuple(sorted(in_hand, key=_sort_key)),
            fyi=tuple(sorted(fyi, key=_sort_key)),
            recently_resolved=tuple(
                sorted(resolved, key=lambda p: p.resolved_on or today, reverse=True)
            ),
            last_sync_at=self._runs.last_finished_at(),
        )
