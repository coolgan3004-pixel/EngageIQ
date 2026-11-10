from __future__ import annotations

from datetime import date

from app.domain.entities import ActionItem, SprintMembership
from app.domain.enums import Priority, SourceKind, WorkItemType, WorkState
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
from app.domain.rules.work_item_rules import (
    BlockedWorkRule,
    CarryoverRule,
    StalledWorkRule,
    UnassignedWorkRule,
)
from tests.builders import ctx, item, settings, sprint, standup

S6 = sprint()  # Mon 3 Mar - Fri 14 Mar 2025, 10 working days


# ---------------------------------------------------------------- R01 burn
def test_burn_behind_flags_gap_and_escalates_near_end() -> None:
    items = (item("1", WorkState.DONE, 5), item("2", points=5), item("3", points=10))
    c = ctx(date(2025, 3, 12), current_sprint=S6, current_items=items, sprints=(S6,))
    findings = SprintBurnBehindRule().evaluate(c, settings("R01"))
    assert len(findings) == 1
    assert findings[0].priority is Priority.P1  # 2 working days left
    assert findings[0].metrics["committed_points"] == 20


def test_burn_on_track_not_flagged() -> None:
    items = (item("1", WorkState.DONE, 10), item("2", points=10))
    c = ctx(date(2025, 3, 7), current_sprint=S6, current_items=items)
    assert SprintBurnBehindRule().evaluate(c, settings("R01")) == []


def test_burn_ignored_early_in_sprint() -> None:
    c = ctx(date(2025, 3, 4), current_sprint=S6, current_items=(item("1", points=10),))
    assert SprintBurnBehindRule().evaluate(c, settings("R01", min_elapsed_pct=30)) == []


def test_burn_counts_testing_credit_and_ignores_stretch() -> None:
    items = (item("1", WorkState.IN_TESTING, 10), item("2", WorkState.DONE, 0), item("3", points=50, is_stretch=True))
    c = ctx(date(2025, 3, 7), current_sprint=S6, current_items=items)
    # day 5/10 -> expected 5 of 10; progress 10*1.0 credit -> on track
    assert SprintBurnBehindRule().evaluate(c, settings("R01", testing_credit=1.0)) == []


# ---------------------------------------------------------------- R02 sprint ending
def test_sprint_ending_with_untested_items() -> None:
    items = (item("1", WorkState.IN_PROGRESS), item("2", WorkState.IN_TESTING))
    c = ctx(date(2025, 3, 13), current_sprint=S6, current_items=items)
    findings = SprintEndingWithOpenWorkRule().evaluate(c, settings("R02"))
    assert findings and findings[0].metrics["open_items"] == 1


def test_sprint_not_ending_not_flagged() -> None:
    c = ctx(date(2025, 3, 5), current_sprint=S6, current_items=(item("1"),))
    assert SprintEndingWithOpenWorkRule().evaluate(c, settings("R02")) == []


# ---------------------------------------------------------------- R03 blocked
def test_blocked_item_from_tracker_after_two_days() -> None:
    blocked = item("9", is_blocked=True, blocked_since=date(2025, 3, 6), blocked_reason="DB access")
    c = ctx(date(2025, 3, 7), sources=[SourceKind.JIRA], current_sprint=S6, current_items=(blocked,))
    findings = BlockedWorkRule().evaluate(c, settings("R03", min_working_days=2))
    assert findings and findings[0].subject == "item:9"


def test_blocked_from_consecutive_mom_blockers() -> None:
    meetings = tuple(standup(d, present=["kalai"], blockers={"kalai": "waiting on DB access"})
                     for d in (date(2025, 3, 6), date(2025, 3, 7), date(2025, 3, 10)))
    c = ctx(date(2025, 3, 10), standups=meetings)
    findings = BlockedWorkRule().evaluate(c, settings("R03", min_working_days=3))
    assert findings and findings[0].metrics["days"] == 3


def test_missing_mom_day_breaks_blocker_streak() -> None:
    meetings = (
        standup(date(2025, 3, 5), blockers={"kalai": "waiting on DB"}),
        standup(date(2025, 3, 7), blockers={"kalai": "waiting on DB"}),  # 6 Mar missing
    )
    c = ctx(date(2025, 3, 7), standups=meetings)
    assert BlockedWorkRule().evaluate(c, settings("R03", min_working_days=2)) == []


# ---------------------------------------------------------------- R04 stalled
def test_stalled_item_by_status_age() -> None:
    stale = item("5", status_since=date(2025, 3, 3))
    fresh = item("6", status_since=date(2025, 3, 6))
    c = ctx(date(2025, 3, 7), current_sprint=S6, current_items=(stale, fresh))
    findings = StalledWorkRule().evaluate(c, settings("R04", min_working_days=3))
    assert [f.subject for f in findings] == ["item:5"]


# ---------------------------------------------------------------- R05 carryover
def _m(item_id: str, key: str, end: date, state: WorkState) -> SprintMembership:
    return SprintMembership(item_id, key, key.upper(), end, state)


def test_carryover_across_three_sprints_is_p1() -> None:
    memberships = (
        _m("7", "s4", date(2025, 2, 14), WorkState.IN_PROGRESS),
        _m("7", "s5", date(2025, 2, 28), WorkState.IN_TESTING),
    )
    c = ctx(date(2025, 3, 5), current_sprint=S6, current_items=(item("7"),), memberships=memberships)
    findings = CarryoverRule().evaluate(c, settings("R05"))
    assert findings[0].metrics["sprints"] == 3
    assert findings[0].priority is Priority.P1


def test_carryover_resets_after_completed_membership() -> None:
    memberships = (
        _m("7", "s4", date(2025, 2, 14), WorkState.DONE),  # reopened afterwards
        _m("7", "s5", date(2025, 2, 28), WorkState.IN_PROGRESS),
    )
    c = ctx(date(2025, 3, 5), current_sprint=S6, current_items=(item("7"),), memberships=memberships)
    findings = CarryoverRule().evaluate(c, settings("R05"))
    assert findings[0].metrics["sprints"] == 2
    assert findings[0].priority is None


def test_carryover_requires_consecutive_sprints() -> None:
    memberships = (
        _m("7", "s4", date(2025, 2, 14), WorkState.IN_PROGRESS),
        _m("8", "s5", date(2025, 2, 28), WorkState.DONE),  # 7 was removed in s5
    )
    c = ctx(date(2025, 3, 5), current_sprint=S6, current_items=(item("7"),), memberships=memberships)
    assert CarryoverRule().evaluate(c, settings("R05")) == []


def test_carryover_counts_previous_sprint_ending_on_current_start_day() -> None:
    # Jira sprint 22 started 05 Nov, the same day the workbook's sprint 21 ended.
    memberships = (_m("7", "s5", S6.start, WorkState.IN_PROGRESS),)  # type: ignore[arg-type]
    c = ctx(date(2025, 3, 5), current_sprint=S6, current_items=(item("7"),), memberships=memberships)
    findings = CarryoverRule().evaluate(c, settings("R05"))
    assert [f.metrics["sprints"] for f in findings] == [2]


# ---------------------------------------------------------------- R06/R07
def test_scope_creep_from_metrics_and_added_items() -> None:
    s = sprint(committed_points=20, scope_change_points=2)
    items = (item("1", points=10), item("2", points=6, added_after_start=True))
    findings = ScopeCreepRule().evaluate(ctx(date(2025, 3, 5), current_sprint=s, current_items=items),
                                         settings("R06", threshold_pct=15))
    assert findings[0].metrics["added_points"] == 6


def test_unassigned_committed_items() -> None:
    items = (item("1", assignees=()), item("2"))
    findings = UnassignedWorkRule().evaluate(ctx(date(2025, 3, 5), current_sprint=S6, current_items=items),
                                             settings("R07"))
    assert findings[0].metrics["count"] == 1


# ---------------------------------------------------------------- R08 absence
def test_absence_three_consecutive_days() -> None:
    meetings = tuple(standup(d, absent=["raj"]) for d in (date(2025, 3, 6), date(2025, 3, 7), date(2025, 3, 10)))
    c = ctx(date(2025, 3, 10), standups=meetings, current_sprint=S6, current_items=(item("1"),))
    findings = ResourceAbsenceRule().evaluate(c, settings("R08", consecutive_days=3))
    assert findings[0].subject == "person:raj"
    assert findings[0].priority is None  # unplanned -> configured default priority
    assert findings[0].metrics["open_points"] == 5


def test_not_mentioned_is_never_absent() -> None:
    meetings = tuple(standup(d, present=["kalai"]) for d in (date(2025, 3, 6), date(2025, 3, 7), date(2025, 3, 10)))
    c = ctx(date(2025, 3, 10), standups=meetings)
    assert ResourceAbsenceRule().evaluate(c, settings("R08", consecutive_days=3)) == []


def test_planned_leave_uses_leave_priority() -> None:
    meetings = tuple(standup(d, leave=["srini"]) for d in (date(2025, 3, 6), date(2025, 3, 7), date(2025, 3, 10)))
    c = ctx(date(2025, 3, 10), standups=meetings)
    findings = ResourceAbsenceRule().evaluate(c, settings("R08", consecutive_days=3, leave_priority="P3"))
    assert findings[0].priority is Priority.P3


def test_absence_streak_ignores_weekend_and_holiday() -> None:
    meetings = (standup(date(2025, 3, 7), absent=["raj"]), standup(date(2025, 3, 10), absent=["raj"]))
    c = ctx(date(2025, 3, 10), standups=meetings)
    assert ResourceAbsenceRule().evaluate(c, settings("R08", consecutive_days=2))


def test_stale_mom_does_not_trigger_absence() -> None:
    meetings = tuple(standup(d, absent=["raj"]) for d in (date(2025, 3, 3), date(2025, 3, 4), date(2025, 3, 5)))
    c = ctx(date(2025, 3, 14), standups=meetings)
    assert ResourceAbsenceRule().evaluate(c, settings("R08", consecutive_days=3)) == []


# ---------------------------------------------------------------- R09/R15
def test_missing_standup_days() -> None:
    c = ctx(date(2025, 3, 10), standups=(standup(date(2025, 3, 7)),))
    findings = MissingStandupRule().evaluate(c, settings("R09", lookback_working_days=5, min_missing=2))
    assert findings[0].metrics["missing_days"] == 4


def test_no_standup_update_streak() -> None:
    earlier = standup(date(2025, 3, 5), present=["raj", "kalai", "srini"])
    silent = tuple(standup(d, present=["raj", "kalai"]) for d in (date(2025, 3, 6), date(2025, 3, 7), date(2025, 3, 10)))
    findings = NoStandupUpdateRule().evaluate(ctx(date(2025, 3, 10), standups=(earlier, *silent)), settings("R15"))
    assert [f.subject for f in findings] == ["person:srini"]


def test_no_standup_update_ignores_people_never_seen_in_standups() -> None:
    # Srini never took part in a recent standup (e.g. onsite / client) - not flagged.
    meetings = tuple(standup(d, present=["raj", "kalai"]) for d in (date(2025, 3, 6), date(2025, 3, 7), date(2025, 3, 10)))
    assert NoStandupUpdateRule().evaluate(ctx(date(2025, 3, 10), standups=meetings), settings("R15")) == []


# ---------------------------------------------------------------- R10/R11/R12
def test_external_defect_flagged() -> None:
    defect = item("900", item_type=WorkItemType.DEFECT, is_external=True, priority="Major")
    findings = DefectPressureRule().evaluate(ctx(date(2025, 3, 5), current_sprint=S6, current_items=(defect,)),
                                             settings("R10"))
    assert findings[0].subject.endswith(":external")


def test_overdue_action_item() -> None:
    actions = (
        ActionItem("Share ETA", date(2025, 3, 3), owner="Raj", due=date(2025, 3, 5)),
        ActionItem("Closed one", date(2025, 3, 3), due=date(2025, 3, 4), is_closed=True),
        ActionItem("Future", date(2025, 3, 3), due=date(2025, 3, 20)),
    )
    findings = OverdueActionItemRule().evaluate(ctx(date(2025, 3, 7), action_items=actions), settings("R11"))
    assert len(findings) == 1 and findings[0].metrics["days"] == 2


def test_resource_overload() -> None:
    items = (item("1", points=8), item("2", points=8), item("3", points=4, assignees=("kalai",)))
    c = ctx(date(2025, 3, 3), current_sprint=S6, current_items=items)
    findings = ResourceOverloadRule().evaluate(c, settings("R12", tolerance_pct=20))
    assert [f.subject for f in findings] == ["person:raj"]
    last_day = ctx(date(2025, 3, 13), current_sprint=S6, current_items=items)
    assert ResourceOverloadRule().evaluate(last_day, settings("R12", min_remaining_days=2)) == []


# ---------------------------------------------------------------- R13/R14
def test_stale_sprint_data_when_no_current_sprint() -> None:
    old = sprint(end=date(2025, 3, 14))
    findings = StaleSprintDataRule().evaluate(ctx(date(2025, 3, 19), sprints=(old,)), settings("R13"))
    assert findings[0].metrics["working_days_since_end"] == 3


def test_no_stale_finding_with_current_sprint() -> None:
    c = ctx(date(2025, 3, 5), sprints=(S6,), current_sprint=S6)
    assert StaleSprintDataRule().evaluate(c, settings("R13")) == []


def test_audit_pending_after_grace() -> None:
    closed = sprint(end=date(2025, 3, 14), audit_status=None)
    c = ctx(date(2025, 3, 19), sprints=(closed,))
    assert MetricsAuditPendingRule().evaluate(c, settings("R14", grace_working_days=2))
    done = sprint(end=date(2025, 3, 14), audit_status="Done")
    assert MetricsAuditPendingRule().evaluate(ctx(date(2025, 3, 19), sprints=(done,)), settings("R14")) == []
