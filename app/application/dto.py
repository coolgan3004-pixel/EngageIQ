from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime

from app.domain.entities import Project, Sprint, SprintMembership, WorkItem
from app.domain.enums import HealthStatus, SourceKind, SourceState, WorkState
from app.domain.problem import Problem
from app.domain.rules.base import RulePolicy, RuleSettings
from app.domain.scorecard import Scorecard, TrackThresholds


_BRACKETS = re.compile(r"[\[(][^\])]*[\])]")
_STATUS_KEYWORDS: tuple[tuple[WorkState, tuple[str, ...]], ...] = (
    (WorkState.DONE, ("defect rejected", "closed", "completed", "done", "resolved", "qa has been completed",
                      "delivered", "released", "merged")),
    (WorkState.IN_TESTING, ("verify", "verfiy", "verification", "testing", "being tested", "ready for test",
                            "ready to be tested", "qa", "uat", "bounceback")),
    (WorkState.IN_REVIEW, ("review", "pr raised", "pull request")),
    (WorkState.IN_PROGRESS, ("develop", "progress", "progess", "analysis", "research", "need more info",
                             "needs more info", "poc", "blocked", "on hold", "rejected", "fix", "carried",
                             "carry forward", "moved to next sprint", "working")),
    (WorkState.NOT_STARTED, ("not started", "to do", "todo", "open", "new", "backlog", "approved", "ready")),
)


def classify_status(raw: str) -> WorkState:
    """Keyword fallback for status wording that is not in the explicit mapping (typos included)."""
    text = _BRACKETS.sub(" ", raw.lower()).strip() or raw.lower()
    for state, keywords in _STATUS_KEYWORDS:
        if any(k in text for k in keywords):
            return state
    return WorkState.UNKNOWN


@dataclass(frozen=True)
class StatusMapping:
    """Maps raw tool statuses (Jira/Excel) to normalised work states. Case-insensitive.

    Exact names first (configurable), then a keyword fallback so wording such as
    "Being Developed", "Verfiy" or "Not Started [Carried to next sprint]" is still understood.
    """

    states: Mapping[str, WorkState]

    def state_of(self, raw: str | None) -> WorkState:
        if not raw:
            return WorkState.UNKNOWN
        exact = self.states.get(raw.strip().lower())
        return exact if exact is not None else classify_status(raw)

    def is_known(self, raw: str | None) -> bool:
        return bool(raw) and self.state_of(raw) is not WorkState.UNKNOWN


@dataclass(frozen=True)
class MetricsWorkbookConfig:
    path: str
    dashboard_sheet: str = "Dashboard"
    status_sheet_suffix: str = "-Status"
    defects_sheet_suffix: str = "-Defects"
    qa_path: str | None = None


@dataclass(frozen=True)
class MomFolderConfig:
    folder: str
    patterns: tuple[str, ...] = ("*.txt",)
    lookback_days: int = 45


@dataclass(frozen=True)
class ProjectSources:
    """Everything needed to monitor one project (discovered folder + optional configuration)."""

    project: Project
    status_mapping: StatusMapping
    metrics: MetricsWorkbookConfig | None = None
    mom: MomFolderConfig | None = None
    thresholds: TrackThresholds = field(default_factory=TrackThresholds)
    config_file: str | None = None


@dataclass(frozen=True)
class RuleDefinition:
    settings: RuleSettings
    policy: RulePolicy


@dataclass(frozen=True)
class SourceFile:
    path: str
    name: str
    sha256: str
    size: int
    modified_at: datetime


@dataclass(frozen=True)
class SprintMetricsData:
    sprints: tuple[Sprint, ...]
    items: tuple[WorkItem, ...]
    memberships: tuple[SprintMembership, ...]
    team_emails: tuple[str, ...] = ()
    people_seen: tuple[str, ...] = ()
    current_sprint_name: str | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceStatus:
    kind: SourceKind
    state: SourceState
    message: str
    detail: str | None = None


@dataclass(frozen=True)
class SprintProgress:
    key: str
    name: str
    start: date | None
    end: date | None
    day_number: int
    total_days: int
    remaining_days: int
    committed_points: float
    done_points: float
    testing_points: float
    open_items: int
    source: SourceKind

    @property
    def done_pct(self) -> float:
        return 0.0 if self.committed_points <= 0 else self.done_points / self.committed_points * 100

    @property
    def expected_pct(self) -> float:
        return 0.0 if self.total_days <= 0 else self.day_number / self.total_days * 100


@dataclass(frozen=True)
class ProjectSummary:
    code: str
    name: str
    account: str
    as_of: date
    health: HealthStatus
    health_reasons: tuple[str, ...]
    counts: Mapping[str, int]
    sprint: SprintProgress | None
    sources: tuple[SourceStatus, ...]
    synced_at: datetime | None = None
    scorecard: Scorecard | None = None
    delivery_manager: str | None = None
    folder: str | None = None

    @property
    def health_score(self) -> float | None:
        return self.scorecard.health_score if self.scorecard else None


@dataclass(frozen=True)
class DiscoveredFolder:
    folder: str
    path: str
    included: bool
    reason: str
    project_code: str | None = None
    workbook: str | None = None
    qa_workbook: str | None = None
    mom_folder: str | None = None
    config_file: str | None = None


@dataclass(frozen=True)
class ProjectSyncResult:
    project_code: str
    ok: bool
    summary: ProjectSummary | None
    detections: int
    error: str | None = None


@dataclass(frozen=True)
class SyncRunResult:
    run_id: int
    run_date: date
    started_at: datetime
    finished_at: datetime
    projects: tuple[ProjectSyncResult, ...]

    @property
    def ok(self) -> bool:
        return all(p.ok for p in self.projects)


@dataclass(frozen=True)
class TodayView:
    today: date
    projects: tuple[ProjectSummary, ...]
    act_now: tuple[Problem, ...]
    attention: tuple[Problem, ...]
    follow_ups: tuple[Problem, ...]
    in_hand: tuple[Problem, ...]
    fyi: tuple[Problem, ...]
    recently_resolved: tuple[Problem, ...]
    last_sync_at: datetime | None = None
