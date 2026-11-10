"""Built-in rule catalog. Add a new rule by implementing ``Rule`` and listing it here."""

from __future__ import annotations

from app.domain.rules.base import Rule
from app.domain.rules.mom_rules import StandupRiskRule, StuckItemInStandupRule
from app.domain.rules.people_rules import (
    MissingStandupRule,
    NoStandupUpdateRule,
    OverdueActionItemRule,
    ResourceAbsenceRule,
    ResourceOverloadRule,
)
from app.domain.rules.quality_rules import DefectPressureRule
from app.domain.rules.sprint_rules import (
    MetricsAuditPendingRule,
    ScopeCreepRule,
    SprintBurnBehindRule,
    SprintEndingWithOpenWorkRule,
    StaleSprintDataRule,
)
from app.domain.rules.track_rules import (
    AttendanceRule,
    BouncebackRule,
    CodeReviewCommentsRule,
    CriticalResourceRule,
    QualityTrendRule,
    TeamLeaveRule,
)
from app.domain.rules.work_item_rules import (
    BlockedWorkRule,
    CarryoverRule,
    StalledWorkRule,
    UnassignedWorkRule,
)


def builtin_rules() -> list[Rule]:
    return [
        SprintBurnBehindRule(),
        SprintEndingWithOpenWorkRule(),
        BlockedWorkRule(),
        StalledWorkRule(),
        CarryoverRule(),
        ScopeCreepRule(),
        UnassignedWorkRule(),
        ResourceAbsenceRule(),
        MissingStandupRule(),
        DefectPressureRule(),
        OverdueActionItemRule(),
        ResourceOverloadRule(),
        StaleSprintDataRule(),
        MetricsAuditPendingRule(),
        NoStandupUpdateRule(),
        StandupRiskRule(),
        StuckItemInStandupRule(),
        CodeReviewCommentsRule(),
        BouncebackRule(),
        QualityTrendRule(),
        TeamLeaveRule(),
        CriticalResourceRule(),
        AttendanceRule(),
    ]
