"""Portfolio configuration + automatic project discovery (read-only).

* ``config/portfolio.yaml``          portfolio defaults: exclusions, file patterns, thresholds
* ``config/rules.yaml``              alert rules (thresholds, priorities, management policy)
* ``config/projects/<Folder>.json``  optional per-project settings (healthRules, team, rules)
* ``<project folder>/Configuration.json`` (OneDrive, read-only) - same format; local file wins

Every sub-folder of the projects root (the OneDrive folder chosen in Settings, or an uploaded ZIP)
that contains a sprint metrics workbook is a project. Nothing has to be registered by hand.
"""

from __future__ import annotations

import fnmatch
import json
import logging
import os
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any

import yaml

from app.application.dto import (
    DiscoveredFolder,
    MetricsWorkbookConfig,
    MomFolderConfig,
    ProjectSources,
    RuleDefinition,
    StatusMapping,
)
from app.domain.entities import Project, Resource, is_client_role
from app.domain.enums import Priority, WorkState
from app.domain.rules.base import RulePolicy, RuleSettings
from app.domain.scorecard import TrackThresholds
from app.domain.value_objects import WorkingCalendar
from app.infrastructure.config.schema import (
    WEEKDAYS,
    HealthRulesModel,
    PortfolioModel,
    ProjectConfigModel,
    RulesFileModel,
)

logger = logging.getLogger(__name__)

DEFAULT_STATUS_MAPPING: Mapping[WorkState, tuple[str, ...]] = {
    WorkState.NOT_STARTED: (
        "Story Approved", "Defect Found", "Defect Verified", "To Do", "Open", "New",
        "Backlog", "Selected for Development",
    ),
    WorkState.IN_PROGRESS: (
        "Story Being Developed", "Defect Being Fixed", "Inprogress", "In Progress",
        "In Development", "Reopened", "Story Analysis Inprogress", "Story Analysis In Progress",
        "Story Analysis Completed", "Defect Needs More Info", "Analysis Completed", "Research Completed",
        "Being Developed", "Story Need More Info", "Story Needs More Info", "Defect Need More Info",
    ),
    WorkState.IN_REVIEW: ("Story Peer Review", "Defect Peer Review", "Peer Review", "Code Review", "In Review"),
    WorkState.IN_TESTING: (
        "Story Ready For Testing", "Story Being Tested", "In Testing", "Ready for QA", "In QA",
        "QA", "Product Owner - Verify", "UAT", "Defect Fixed", "Defect Ready For Testing",
    ),
    WorkState.DONE: (
        "Story Completed", "Closed", "Done", "Resolved", "Completed", "Defect Closed",
        "Defect Rejected", "Testcase Completed",
    ),
}

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_CODE = re.compile(r"[^A-Za-z0-9]+")
_CACHE_SECONDS = 30.0


class ConfigError(ValueError):
    pass


def expand_vars(value: str, extra: Mapping[str, str]) -> str:
    def repl(match: re.Match[str]) -> str:
        name = match.group(1)
        return extra.get(name) or os.environ.get(name) or match.group(0)

    return _VAR.sub(repl, value)


def project_code_for(folder: str) -> str:
    return _CODE.sub("-", folder.strip()).strip("-").upper()


def build_status_mapping(overrides: Mapping[str, Sequence[str]] | None = None) -> StatusMapping:
    states: dict[str, WorkState] = {}
    for state, defaults in DEFAULT_STATUS_MAPPING.items():
        for name in defaults:
            states[name.lower()] = state
    for state_name, configured in (overrides or {}).items():
        for name in configured:
            states[name.strip().lower()] = WorkState(state_name)
    return StatusMapping(states)


_HEALTH_FIELDS = {
    "max_bounceback_count", "max_crc_count", "minimum_attendance", "minimum_sprint_progress",
    "max_external_defects", "max_review_days", "max_leave_pct", "missed_standup_streak",
    "long_absence_days", "amber_gap_pct", "red_gap_pct",
}


def apply_health_rules(base: TrackThresholds, rules: HealthRulesModel) -> TrackThresholds:
    values: dict[str, Any] = {
        name: getattr(rules, name) for name in _HEALTH_FIELDS if getattr(rules, name) is not None
    }
    if rules.weights is not None:
        values.update(weight_commitment=rules.weights.commitment, weight_delivery=rules.weights.delivery,
                      weight_resource=rules.weights.resource)
    if rules.bands is not None:
        values.update(band_excellent=rules.bands.excellent, band_healthy=rules.bands.healthy,
                      band_at_risk=rules.bands.at_risk)
    known = {f.name for f in fields(TrackThresholds)}
    return replace(base, **{k: v for k, v in values.items() if k in known})


def _read_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a mapping")
    return data


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a JSON object")
    return data


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        elif value not in (None, "", [], {}):
            merged[key] = value
    return merged


def _find(folder: Path, patterns: Sequence[str], exclude: Sequence[str] = ()) -> Path | None:
    try:
        names = sorted(p.name for p in folder.iterdir() if p.is_file())
    except OSError:
        return None
    matches = [
        n for n in names
        if any(fnmatch.fnmatch(n.lower(), p.lower()) for p in patterns)
        and not any(fnmatch.fnmatch(n.lower(), x.lower()) for x in exclude)
        and not n.startswith("~$")
    ]
    if not matches:
        return None
    preferred = [n for n in matches if n.lower().startswith(folder.name.lower())]
    return folder / (preferred or matches)[0]


@dataclass(frozen=True)
class _Candidate:
    folder: str
    path: Path | None
    config: ProjectConfigModel
    config_file: str | None
    report: DiscoveredFolder


class PortfolioConfigRepository:
    """Implements IProjectCatalog and IRuleConfigProvider."""

    def __init__(
        self,
        config_dir: Path,
        onedrive_root: str | None,
        variables: Mapping[str, str] | None = None,
        cache_seconds: float = _CACHE_SECONDS,
    ) -> None:
        self._dir = config_dir
        self._root = Path(onedrive_root) if onedrive_root else None
        self._vars = dict(variables or {})
        self._cache_seconds = cache_seconds
        self._cache: tuple[float, list[_Candidate]] | None = None

    # ------------------------------------------------------------------ files
    @property
    def config_dir(self) -> Path:
        return self._dir

    @property
    def rules_path(self) -> Path:
        return self._dir / "rules.yaml"

    @property
    def portfolio_path(self) -> Path:
        return self._dir / "portfolio.yaml"

    @property
    def projects_dir(self) -> Path:
        return self._dir / "projects"

    @property
    def onedrive_root(self) -> Path | None:
        return self._root

    def portfolio(self) -> PortfolioModel:
        if not self.portfolio_path.exists():
            return PortfolioModel()
        try:
            return PortfolioModel.model_validate(_read_yaml(self.portfolio_path))
        except Exception as exc:
            raise ConfigError(f"Invalid portfolio.yaml: {exc}") from exc

    def _local_configs(self) -> dict[str, tuple[dict[str, Any], str]]:
        result: dict[str, tuple[dict[str, Any], str]] = {}
        if not self.projects_dir.exists():
            return result
        for path in sorted(self.projects_dir.glob("*.json")):
            if path.name.startswith(("_", ".")):
                continue
            data = _read_json(path)
            folder = str(data.get("folder") or path.stem)
            result[folder.lower()] = (data, str(path))
        return result

    # ------------------------------------------------------------------ discovery
    def _candidates(self) -> list[_Candidate]:
        now = time.monotonic()
        if self._cache and now - self._cache[0] < self._cache_seconds:
            return self._cache[1]
        portfolio = self.portfolio()
        local = self._local_configs()
        excluded = {f.lower() for f in portfolio.exclude_folders}
        candidates: list[_Candidate] = []
        seen: set[str] = set()
        if self._root is not None and self._root.is_dir():
            for folder in sorted(p for p in self._root.iterdir() if p.is_dir()):
                key = folder.name.lower()
                seen.add(key)
                candidates.append(self._candidate(folder.name, folder, portfolio, local.get(key), key in excluded))
        for key, (data, file) in local.items():
            if key not in seen:
                candidates.append(self._candidate(str(data.get("folder") or Path(file).stem), None,
                                                  portfolio, (data, file), False))
        self._cache = (now, candidates)
        return candidates

    def _candidate(
        self,
        folder: str,
        path: Path | None,
        portfolio: PortfolioModel,
        local: tuple[dict[str, Any], str] | None,
        excluded: bool,
    ) -> _Candidate:
        raw: dict[str, Any] = {}
        config_files: list[str] = []
        in_folder = path / portfolio.project_config_file if path else None
        try:
            if in_folder is not None and in_folder.is_file():
                raw = _read_json(in_folder)
                config_files.append(str(in_folder))
            if local is not None:
                raw = _merge(raw, local[0])
                config_files.append(local[1])
            config = ProjectConfigModel.model_validate(raw)
        except Exception as exc:
            report = DiscoveredFolder(folder, str(path or ""), False, f"invalid configuration: {exc}",
                                      config_file=", ".join(config_files) or None)
            return _Candidate(folder, path, ProjectConfigModel(), None, report)
        code = config.code or project_code_for(folder)
        workbook = Path(expand_vars(config.sources.workbook, self._vars)) if config.sources.workbook else (
            _find(path, portfolio.workbook_patterns, portfolio.qa_workbook_patterns) if path else None)
        qa = Path(expand_vars(config.sources.qa_workbook, self._vars)) if config.sources.qa_workbook else (
            _find(path, portfolio.qa_workbook_patterns) if path else None)
        mom: Path | None = None
        if config.sources.mom_folder:
            mom = Path(expand_vars(config.sources.mom_folder, self._vars))
        elif path is not None:
            mom = next((path / m for m in portfolio.mom_folders if (path / m).is_dir()), None)
        if excluded:
            included, reason = False, "excluded in portfolio.yaml"
        elif not config.enabled:
            included, reason = False, "disabled in project configuration"
        elif workbook is None and mom is None:
            included, reason = False, "no sprint metrics workbook or MOM folder found"
        else:
            parts = [p for p, ok in (("sprint metrics", workbook), ("QA capture", qa), ("MOM", mom)) if ok]
            included, reason = True, "found " + ", ".join(parts)
        report = DiscoveredFolder(
            folder=folder, path=str(path or ""), included=included, reason=reason,
            project_code=code if included else None,
            workbook=str(workbook) if workbook else None, qa_workbook=str(qa) if qa else None,
            mom_folder=str(mom) if mom else None,
            config_file=", ".join(config_files) or None,
        )
        return _Candidate(folder, path, config, ", ".join(config_files) or None, report)

    def discovery_report(self) -> list[DiscoveredFolder]:
        return [c.report for c in self._candidates()]

    def refresh(self) -> None:
        self._cache = None

    def set_root(self, root: str | None) -> None:
        """Switch the projects root at runtime (OneDrive folder or an extracted upload)."""
        self._root = Path(root) if root else None
        if root:
            self._vars["ENGAGEIQ_ONEDRIVE_ROOT"] = root
        self.refresh()

    # ------------------------------------------------------------------ projects
    def load(self) -> list[ProjectSources]:
        portfolio = self.portfolio()
        return [self._to_sources(c, portfolio) for c in self._candidates() if c.report.included]

    def _to_sources(self, candidate: _Candidate, portfolio: PortfolioModel) -> ProjectSources:
        cfg = candidate.config
        report = candidate.report
        assert report.project_code is not None
        working_days = cfg.working_days or portfolio.working_days
        calendar = WorkingCalendar(
            working_weekdays=frozenset(WEEKDAYS[d[:3].lower()] for d in working_days),
            holidays=frozenset([*portfolio.holidays, *cfg.holidays]),
        )
        contacts = {k: v for k, v in {
            "delivery_manager": cfg.delivery_manager, "project_lead": cfg.project_lead,
            "tech_lead": cfg.tech_lead, "client_po": cfg.client_po,
        }.items() if v}
        resources = tuple(
            Resource(
                key=m.key or _CODE.sub("_", (m.email.split("@")[0] if m.email else m.name).lower()).strip("_"),
                display_name=m.name, email=m.email.lower() if m.email else None, aliases=tuple(m.aliases),
                role=m.role, allocation_pct=m.allocation_pct,
                # Client-role users are not part of the delivery team's standup or sprint.
                expected_in_standup=m.expected_in_standup and not is_client_role(m.role), critical=m.critical,
            )
            for m in cfg.team
        )
        project = Project(
            code=report.project_code,
            name=cfg.project_name or candidate.folder,
            account=cfg.account or portfolio.account,
            calendar=calendar,
            timezone=cfg.timezone or portfolio.timezone,
            business_priority=cfg.business_priority,
            contacts=contacts,
            resources=resources,
            capacity_points_per_person=cfg.capacity_points_per_person,
            folder=candidate.folder,
        )
        metrics = MetricsWorkbookConfig(path=report.workbook, qa_path=report.qa_workbook) if report.workbook else None
        mom = MomFolderConfig(
            folder=report.mom_folder,
            patterns=tuple(cfg.sources.mom_patterns or portfolio.mom_patterns),
            lookback_days=portfolio.mom_lookback_days,
        ) if report.mom_folder else None
        thresholds = apply_health_rules(apply_health_rules(TrackThresholds(), portfolio.health_rules),
                                        cfg.health_rules)
        return ProjectSources(
            project=project,
            status_mapping=build_status_mapping({str(k): v for k, v in cfg.status_mapping.items()}),
            metrics=metrics,
            mom=mom,
            thresholds=thresholds,
            config_file=candidate.config_file,
        )

    def thresholds_for(self, project_code: str) -> TrackThresholds:
        for sources in self.load():
            if sources.project.code == project_code:
                return sources.thresholds
        return apply_health_rules(TrackThresholds(), self.portfolio().health_rules)

    # ------------------------------------------------------------------ rules
    def _rules_model(self) -> RulesFileModel:
        try:
            return RulesFileModel.model_validate(_read_yaml(self.rules_path))
        except FileNotFoundError as exc:
            raise ConfigError(f"Missing {self.rules_path}") from exc
        except Exception as exc:
            raise ConfigError(f"Invalid rules config: {exc}") from exc

    def rules_for(self, project_code: str) -> dict[str, RuleDefinition]:
        rules = self._rules_model().rules
        overrides = {}
        for candidate in self._candidates():
            if candidate.report.project_code == project_code:
                overrides = candidate.config.rules
        result: dict[str, RuleDefinition] = {}
        for rule_id, cfg in rules.items():
            override = overrides.get(rule_id)
            enabled, priority, params = cfg.enabled, cfg.priority, dict(cfg.params)
            if override is not None:
                enabled = override.enabled if override.enabled is not None else enabled
                priority = override.priority or priority
                params.update(override.params)
            result[rule_id] = RuleDefinition(
                settings=RuleSettings(rule_id, enabled, Priority.parse(priority), cfg.version, params),
                policy=RulePolicy(cfg.policy.contact_role, cfg.policy.action, tuple(cfg.policy.questions),
                                  cfg.policy.respond_within_working_days),
            )
        unknown = set(overrides) - set(rules)
        if unknown:
            raise ConfigError(f"Project {project_code} overrides unknown rules: {sorted(unknown)}")
        return result

    # ------------------------------------------------------------------ scaffolding
    def scaffold(self, *, overwrite: bool = False) -> list[Path]:
        """Write a config/projects/<Folder>.json template for every discovered project."""
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for candidate in self._candidates():
            if not candidate.report.included:
                continue
            target = self.projects_dir / f"{candidate.folder}.json"
            if target.exists() and not overwrite:
                continue
            template = {
                "projectName": candidate.folder,
                "folder": candidate.folder,
                "deliveryManager": "",
                "techLead": "",
                "healthRules": {},
                "team": [],
            }
            target.write_text(json.dumps(template, indent=2) + "\n", encoding="utf-8")
            written.append(target)
        self.refresh()
        return written
