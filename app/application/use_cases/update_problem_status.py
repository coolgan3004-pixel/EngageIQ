from __future__ import annotations

from datetime import date

from app.application.interfaces import IClock, IProblemRepository, IProjectCatalog
from app.domain.enums import ProblemStatus
from app.domain.problem import Problem, ProblemEvent
from app.domain.value_objects import WorkingCalendar

_DEFAULT_FOLLOW_UP_DAYS = {
    ProblemStatus.ACKNOWLEDGED: 1,
    ProblemStatus.CONTACTED: 1,
    ProblemStatus.ESCALATED: 2,
}


class ProblemNotFound(LookupError):
    pass


class UpdateProblemStatusUseCase:
    """Records the manager's response (acknowledge / contacted / escalate / defer / resolve)."""

    def __init__(
        self, *, problems: IProblemRepository, catalog: IProjectCatalog, clock: IClock
    ) -> None:
        self._problems = problems
        self._catalog = catalog
        self._clock = clock

    def execute(
        self,
        problem_id: int,
        new_status: ProblemStatus,
        *,
        actor: str,
        note: str | None = None,
        follow_up_on: date | None = None,
        defer_until: date | None = None,
    ) -> Problem:
        problem = self._problems.get(problem_id)
        if problem is None:
            raise ProblemNotFound(problem_id)
        calendar = self._calendar_for(problem.project_code)
        today = self._clock.today()
        if follow_up_on is None and new_status in _DEFAULT_FOLLOW_UP_DAYS:
            follow_up_on = calendar.add_working_days(today, _DEFAULT_FOLLOW_UP_DAYS[new_status])
        problem.change_status(
            new_status,
            today,
            actor=actor,
            note=note,
            follow_up_on=follow_up_on,
            defer_until=defer_until,
        )
        return self._problems.save(problem)

    def history(self, problem_id: int) -> list[ProblemEvent]:
        return self._problems.events(problem_id)

    def _calendar_for(self, project_code: str) -> WorkingCalendar:
        for sources in self._catalog.load():
            if sources.project.code == project_code:
                return sources.project.calendar
        return WorkingCalendar()
