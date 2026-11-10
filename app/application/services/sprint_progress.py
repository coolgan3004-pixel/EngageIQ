from __future__ import annotations

from app.application.dto import SprintProgress
from app.domain.enums import WorkState
from app.domain.rules.base import RuleContext


def compute_sprint_progress(ctx: RuleContext) -> SprintProgress | None:
    sprint = ctx.current_sprint
    if sprint is None:
        return None
    items = ctx.committed_items()
    committed = sprint.committed_points or sum(i.points or 0 for i in items)
    return SprintProgress(
        key=sprint.key,
        name=sprint.name,
        start=sprint.start,
        end=sprint.end,
        day_number=ctx.sprint_elapsed_working_days(),
        total_days=ctx.sprint_total_working_days(),
        remaining_days=ctx.sprint_remaining_working_days(),
        committed_points=float(committed),
        done_points=float(sum(i.points or 0 for i in items if i.state is WorkState.DONE)),
        testing_points=float(sum(i.points or 0 for i in items if i.state is WorkState.IN_TESTING)),
        open_items=sum(1 for i in items if i.is_open),
        source=sprint.source,
    )
