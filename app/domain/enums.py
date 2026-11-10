from __future__ import annotations

from enum import IntEnum, StrEnum


class Priority(IntEnum):
    """Lower value = more urgent."""

    P1 = 1
    P2 = 2
    P3 = 3
    P4 = 4

    @classmethod
    def parse(cls, value: str | int | Priority) -> Priority:
        if isinstance(value, Priority):
            return value
        if isinstance(value, int):
            return cls(value)
        return cls[value.strip().upper()]


class ProblemStatus(StrEnum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    CONTACTED = "contacted"
    ESCALATED = "escalated"
    DEFERRED = "deferred"
    RESOLVED = "resolved"


IN_HAND_STATUSES = frozenset(
    {ProblemStatus.ACKNOWLEDGED, ProblemStatus.CONTACTED, ProblemStatus.ESCALATED}
)


class WorkState(StrEnum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    IN_REVIEW = "in_review"
    IN_TESTING = "in_testing"
    DONE = "done"
    UNKNOWN = "unknown"


class WorkItemType(StrEnum):
    STORY = "story"
    DEFECT = "defect"
    TASK = "task"
    OTHER = "other"


class AttendanceStatus(StrEnum):
    PRESENT = "present"
    ABSENT = "absent"
    ON_LEAVE = "on_leave"
    PARTIAL_LEAVE = "partial_leave"
    MISSED_STANDUP = "missed_standup"
    NOT_MENTIONED = "not_mentioned"
    UNCERTAIN = "uncertain"


class RiskSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RiskCategory(StrEnum):
    CLIENT_DEPENDENCY = "client_dependency"
    REQUIREMENT_CLARITY = "requirement_clarity"
    TECHNICAL_BLOCKER = "technical_blocker"
    ENVIRONMENT_ACCESS = "environment_access"
    RESOURCE_AVAILABILITY = "resource_availability"
    SCHEDULE_SLIP = "schedule_slip"
    QUALITY = "quality"
    SCOPE_CHANGE = "scope_change"
    REVIEW_WAIT = "review_wait"
    OTHER = "other"


class HealthStatus(StrEnum):
    EXCELLENT = "excellent"
    HEALTHY = "healthy"
    AT_RISK = "at_risk"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


class SourceKind(StrEnum):
    JIRA = "jira"
    SPRINT_METRICS = "sprint_metrics"
    MOM = "mom"
    SYSTEM = "system"


class SourceState(StrEnum):
    OK = "ok"
    NOT_CONFIGURED = "not_configured"
    UNAVAILABLE = "unavailable"
    ERROR = "error"
