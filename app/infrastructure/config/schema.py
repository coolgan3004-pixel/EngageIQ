"""Pydantic schemas validating configuration files."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


# Jira integration was removed; these keys may still be present in older project files and are ignored.
LEGACY_JIRA_KEYS = frozenset({
    "jiraUrl", "jiraProjectKey", "mcpEndpoint", "mcpTransport", "mcpCommand", "mcpAuthEnv", "mcpTools",
    "sprintBoardId", "storyPointsField", "sprintField", "flaggedField", "blockedStatuses", "jiraAccountId",
})


def _drop_legacy_jira(data: Any) -> Any:
    if isinstance(data, dict):
        return {k: v for k, v in data.items() if k not in LEGACY_JIRA_KEYS}
    return data


def _check_weekdays(value: list[str]) -> list[str]:
    for day in value:
        if day[:3].lower() not in WEEKDAYS:
            raise ValueError(f"Unknown weekday '{day}'")
    return value


# ------------------------------------------------------------------ health rules (camelCase, as in the spec)
class WeightsModel(_Strict):
    commitment: float = 40
    delivery: float = 35
    resource: float = 25


class BandsModel(_Strict):
    excellent: float = 90
    healthy: float = 75
    at_risk: float = Field(default=60, alias="atRisk")


class HealthRulesModel(_Strict):
    """Every field optional: unset values fall back to the portfolio defaults."""

    max_bounceback_count: int | None = Field(default=None, alias="maxBouncebackCount", ge=0)
    max_crc_count: int | None = Field(default=None, alias="maxCRCCount", ge=0)
    minimum_attendance: float | None = Field(default=None, alias="minimumAttendance", ge=0, le=100)
    minimum_sprint_progress: float | None = Field(default=None, alias="minimumSprintProgress", ge=0, le=100)
    max_external_defects: int | None = Field(default=None, alias="maxExternalDefects", ge=0)
    max_review_days: float | None = Field(default=None, alias="maxReviewDays", ge=0)
    max_leave_pct: float | None = Field(default=None, alias="maxLeavePct", ge=0, le=100)
    missed_standup_streak: int | None = Field(default=None, alias="missedStandupStreak", ge=1)
    long_absence_days: int | None = Field(default=None, alias="longAbsenceDays", ge=1)
    amber_gap_pct: float | None = Field(default=None, alias="amberGapPct", ge=0)
    red_gap_pct: float | None = Field(default=None, alias="redGapPct", ge=0)
    weights: WeightsModel | None = None
    bands: BandsModel | None = None


# ------------------------------------------------------------------ portfolio.yaml
class PortfolioModel(_Strict):
    account: str = "GP"
    timezone: str = "Asia/Kolkata"
    working_days: list[str] = ["Mon", "Tue", "Wed", "Thu", "Fri"]
    holidays: list[date] = []
    exclude_folders: list[str] = []
    workbook_patterns: list[str] = ["* - Sprint Metrics.xlsx"]
    qa_workbook_patterns: list[str] = ["*_QA_Sprint_Metrics_Capture.xlsx"]
    mom_folders: list[str] = ["MOM-Transcript", "MOM"]
    mom_patterns: list[str] = ["*.txt"]
    mom_lookback_days: int = Field(default=30, ge=1, le=400)
    project_config_file: str = "Configuration.json"
    health_rules: HealthRulesModel = HealthRulesModel()

    @field_validator("working_days")
    @classmethod
    def _valid_days(cls, value: list[str]) -> list[str]:
        return _check_weekdays(value)


# ------------------------------------------------------------------ per-project JSON (spec format)
class TeamMemberModel(_Strict):
    name: str
    key: str | None = None
    email: str | None = None
    aliases: list[str] = []
    role: str | None = None
    critical: bool = False
    expected_in_standup: bool = Field(default=True, alias="expectedInStandup")
    allocation_pct: int = Field(default=100, alias="allocationPct", ge=0, le=100)

    @model_validator(mode="before")
    @classmethod
    def _ignore_jira(cls, data: Any) -> Any:
        return _drop_legacy_jira(data)


class RuleOverrideModel(_Strict):
    enabled: bool | None = None
    priority: str | None = None
    params: dict[str, Any] = {}


class SourcesOverrideModel(_Strict):
    """Explicit paths for projects that are not (or not only) discovered from OneDrive."""

    workbook: str | None = None
    qa_workbook: str | None = Field(default=None, alias="qaWorkbook")
    mom_folder: str | None = Field(default=None, alias="momFolder")
    mom_patterns: list[str] | None = Field(default=None, alias="momPatterns")


StateName = Literal["not_started", "in_progress", "in_review", "in_testing", "done"]


class ProjectConfigModel(_Strict):
    project_name: str | None = Field(default=None, alias="projectName")
    folder: str | None = None
    code: str | None = None
    enabled: bool = True
    account: str | None = None
    business_priority: int = Field(default=2, alias="businessPriority", ge=1, le=5)
    delivery_manager: str | None = Field(default=None, alias="deliveryManager")
    project_lead: str | None = Field(default=None, alias="projectLead")
    tech_lead: str | None = Field(default=None, alias="techLead")
    client_po: str | None = Field(default=None, alias="clientPO")
    timezone: str | None = None
    working_days: list[str] | None = Field(default=None, alias="workingDays")
    holidays: list[date] = []
    health_rules: HealthRulesModel = Field(default_factory=HealthRulesModel, alias="healthRules")
    capacity_points_per_person: float | None = Field(default=None, alias="capacityPointsPerPerson")
    team: list[TeamMemberModel] = []
    status_mapping: dict[StateName, list[str]] = Field(default_factory=dict, alias="statusMapping")
    rules: dict[str, RuleOverrideModel] = {}
    sources: SourcesOverrideModel = SourcesOverrideModel()
    notes: str | None = Field(default=None, alias="_notes")

    @model_validator(mode="before")
    @classmethod
    def _ignore_jira(cls, data: Any) -> Any:
        return _drop_legacy_jira(data)

    @field_validator("working_days")
    @classmethod
    def _valid_days(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else _check_weekdays(value)


# ------------------------------------------------------------------ rules.yaml
class RulePolicyModel(_Strict):
    contact_role: str = "project_lead"
    action: str = "Review with {contact}."
    questions: list[str] = []
    respond_within_working_days: int = Field(default=1, ge=0, le=20)


class RuleConfigModel(_Strict):
    enabled: bool = True
    priority: str = "P3"
    version: str = "1.0"
    params: dict[str, Any] = {}
    policy: RulePolicyModel = RulePolicyModel()


class RulesFileModel(_Strict):
    version: int = 1
    rules: dict[str, RuleConfigModel]
