from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from app.domain.enums import Priority, WorkState
from app.infrastructure.config.portfolio import (
    ConfigError,
    PortfolioConfigRepository,
    expand_vars,
    project_code_for,
)
from app.infrastructure.config.schema import PortfolioModel, ProjectConfigModel

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"

PORTFOLIO_YAML = """
account: GP
timezone: Asia/Kolkata
exclude_folders: [Archive]
holidays: [2025-03-05]
health_rules:
  maxCRCCount: 12
  maxLeavePct: 30
  weights: {commitment: 50, delivery: 30, resource: 20}
  bands: {excellent: 85, healthy: 70, atRisk: 55}
"""


def _json(path: Path, data: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture()
def tree(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "OneDrive"
    mcs = root / "MCS"
    (mcs / "MOM-Transcript").mkdir(parents=True)
    (mcs / "MCS - Sprint Metrics.xlsx").write_bytes(b"x")
    (mcs / "MCS_QA_Sprint_Metrics_Capture.xlsx").write_bytes(b"x")
    (mcs / "~$MCS - Sprint Metrics.xlsx").write_bytes(b"lock")
    _json(mcs / "Configuration.json", {
        "projectName": "Member Care", "deliveryManager": "Dee", "jiraUrl": "https://jira.example",
        "jiraProjectKey": "MCS", "mcpEndpoint": "http://onedrive-mcp/mcp", "sprintBoardId": "42",
        "healthRules": {"maxCRCCount": 15, "minimumAttendance": 80},
    })
    (root / "BOH Wave" / "MOM").mkdir(parents=True)
    (root / "Archive").mkdir()
    (root / "Archive" / "Old - Sprint Metrics.xlsx").write_bytes(b"x")
    (root / "Empty Folder").mkdir()
    (root / "notes.txt").write_text("not a folder", encoding="utf-8")

    config = tmp_path / "config"
    config.mkdir()
    (config / "portfolio.yaml").write_text(PORTFOLIO_YAML, encoding="utf-8")
    (config / "rules.yaml").write_text((REPO_CONFIG / "rules.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    _json(config / "projects" / "MCS.json", {
        "jiraUrl": "", "mcpEndpoint": "http://local-mcp/mcp", "mcpTools": {"search": "my_search"},
        "healthRules": {"maxCRCCount": 20},
        "statusMapping": {"done": ["Shipped"]},
        "rules": {"R08": {"priority": "P1", "params": {"consecutive_days": 2}}},
        "team": [
            {"name": "Srinivasu P", "email": "Srinivasu.P@corp.com", "aliases": ["Srini"], "critical": True},
            {"name": "Kalaivani V", "key": "kalai", "expectedInStandup": False},
        ],
    })
    _json(config / "projects" / "_template.json", {"projectName": "ignored"})
    _json(config / "projects" / "Remote.json", {"sources": {"workbook": "${ENGAGEIQ_ONEDRIVE_ROOT}/remote.xlsx"}})
    return root, config


def repo(tree: tuple[Path, Path]) -> PortfolioConfigRepository:
    root, config = tree
    return PortfolioConfigRepository(config, str(root), {"ENGAGEIQ_ONEDRIVE_ROOT": "R:/share"})


def test_discovery_report(tree: tuple[Path, Path]) -> None:
    report = {r.folder: r for r in repo(tree).discovery_report()}
    assert set(report) == {"Archive", "BOH Wave", "Empty Folder", "MCS", "Remote"}
    assert not report["Archive"].included and report["Archive"].reason == "excluded in portfolio.yaml"
    assert not report["Empty Folder"].included and "no sprint metrics workbook" in report["Empty Folder"].reason
    mcs = report["MCS"]
    assert mcs.included and mcs.project_code == "MCS"
    assert mcs.reason == "found sprint metrics, QA capture, MOM"
    assert mcs.workbook is not None and mcs.workbook.endswith("MCS - Sprint Metrics.xlsx")
    assert mcs.qa_workbook is not None and mcs.qa_workbook.endswith("MCS_QA_Sprint_Metrics_Capture.xlsx")
    assert mcs.mom_folder is not None and mcs.mom_folder.endswith("MOM-Transcript")
    assert mcs.config_file is not None and "Configuration.json" in mcs.config_file and "MCS.json" in mcs.config_file
    boh = report["BOH Wave"]
    assert boh.included and boh.project_code == "BOH-WAVE" and boh.workbook is None and boh.reason == "found MOM"
    remote = report["Remote"]
    assert remote.included and remote.path == "" and remote.workbook == str(Path("R:/share/remote.xlsx"))


def test_local_config_wins_over_folder_configuration(tree: tuple[Path, Path]) -> None:
    sources = {s.project.code: s for s in repo(tree).load()}
    assert set(sources) == {"MCS", "BOH-WAVE", "REMOTE"}
    mcs = sources["MCS"]
    assert mcs.project.name == "Member Care" and mcs.project.folder == "MCS"
    assert mcs.project.delivery_manager == "Dee" and mcs.project.account == "GP"
    assert mcs.metrics is not None and mcs.metrics.qa_path is not None
    assert mcs.mom is not None and mcs.mom.patterns == ("*.txt",)
    assert mcs.status_mapping.state_of("shipped") is WorkState.DONE
    assert not mcs.project.calendar.is_working_day(date(2025, 3, 5))  # portfolio holiday
    assert sources["BOH-WAVE"].metrics is None


def test_legacy_jira_settings_are_ignored(tree: tuple[Path, Path]) -> None:
    # Both config layers in the fixture still carry jiraUrl / mcpEndpoint / sprintBoardId / mcpTools.
    _, config = tree
    _json(config / "projects" / "BOH Wave.json", {
        "jiraUrl": "https://x.atlassian.net", "jiraProjectKey": "BOH", "mcpTransport": "stdio",
        "mcpCommand": ["uvx", "mcp-atlassian"], "storyPointsField": "customfield_10016",
        "team": [{"name": "Raj", "jiraAccountId": "acc-1"}],
    })
    r = repo(tree)
    report = {d.folder: d for d in r.discovery_report()}
    assert report["MCS"].included and report["BOH Wave"].included
    assert not hasattr(next(iter(r.load())), "jira")


def test_client_role_members_are_not_expected_in_standup(tree: tuple[Path, Path]) -> None:
    _, config = tree
    _json(config / "projects" / "BOH Wave.json", {"team": [
        {"name": "Nick", "role": "Client"}, {"name": "Milan", "role": "client QA", "expectedInStandup": True},
        {"name": "Raj Kumar", "role": "Developer"},
    ]})
    boh = next(s for s in repo(tree).load() if s.project.code == "BOH-WAVE").project
    by_name = {r.display_name: r for r in boh.resources}
    assert by_name["Nick"].is_client and not by_name["Nick"].expected_in_standup
    assert by_name["Milan"].is_client and not by_name["Milan"].expected_in_standup
    assert not by_name["Raj Kumar"].is_client and by_name["Raj Kumar"].expected_in_standup
    assert [r.display_name for r in boh.standup_team] == ["Raj Kumar"]


def test_health_rules_precedence_into_thresholds(tree: tuple[Path, Path]) -> None:
    r = repo(tree)
    t = r.thresholds_for("MCS")
    assert t.max_crc_count == 20  # config/projects/MCS.json
    assert t.minimum_attendance == 80  # Configuration.json in the OneDrive folder
    assert t.max_leave_pct == 30  # portfolio.yaml
    assert t.max_bounceback_count == 5  # built-in default
    assert (t.weight_commitment, t.weight_delivery, t.weight_resource) == (50, 30, 20)
    assert (t.band_excellent, t.band_healthy, t.band_at_risk) == (85, 70, 55)
    boh = r.thresholds_for("BOH-WAVE")
    assert boh.max_crc_count == 12 and boh.minimum_attendance == 85
    assert r.thresholds_for("UNKNOWN").max_crc_count == 12


def test_team_resources_from_config(tree: tuple[Path, Path]) -> None:
    mcs = next(s for s in repo(tree).load() if s.project.code == "MCS")
    srini = mcs.project.resolve_person("Srini")
    assert srini is not None and srini.key == "srinivasu_p" and srini.critical
    assert srini.email == "srinivasu.p@corp.com"
    kalai = mcs.project.resource("kalai")
    assert kalai is not None and not kalai.expected_in_standup


def test_rule_overrides_and_validation(tree: tuple[Path, Path]) -> None:
    root, config = tree
    rules = repo(tree).rules_for("MCS")
    assert len(rules) == 23
    assert rules["R08"].settings.priority is Priority.P1
    assert rules["R08"].settings.params["consecutive_days"] == 2
    assert rules["R08"].settings.params["include_planned_leave"] is True
    assert repo(tree).rules_for("BOH-WAVE")["R08"].settings.priority is Priority.P2
    _json(config / "projects" / "BOH Wave.json", {"rules": {"R99": {"enabled": False}}})
    with pytest.raises(ConfigError):
        repo(tree).rules_for("BOH-WAVE")


def test_invalid_configuration_excludes_project_with_reason(tree: tuple[Path, Path]) -> None:
    root, _ = tree
    _json(root / "BOH Wave" / "Configuration.json", {"workingDays": ["Funday"]})
    report = {r.folder: r for r in repo(tree).discovery_report()}
    assert not report["BOH Wave"].included and "invalid configuration" in report["BOH Wave"].reason


def test_disabled_project_is_skipped(tree: tuple[Path, Path]) -> None:
    _, config = tree
    _json(config / "projects" / "BOH Wave.json", {"enabled": False})
    report = {r.folder: r for r in repo(tree).discovery_report()}
    assert report["BOH Wave"].reason == "disabled in project configuration"


def test_scaffold_creates_templates_without_overwriting(tree: tuple[Path, Path]) -> None:
    _, config = tree
    mcs_before = (config / "projects" / "MCS.json").read_text(encoding="utf-8")
    r = repo(tree)
    written = r.scaffold()
    assert [p.name for p in written] == ["BOH Wave.json"]
    template = json.loads((config / "projects" / "BOH Wave.json").read_text(encoding="utf-8"))
    assert template["projectName"] == "BOH Wave" and template["folder"] == "BOH Wave"
    assert {"projectName", "folder", "deliveryManager", "healthRules", "team"} <= set(template)
    assert not {k for k in template if k.startswith(("jira", "mcp"))}
    ProjectConfigModel.model_validate(template)
    assert (config / "projects" / "MCS.json").read_text(encoding="utf-8") == mcs_before
    assert not (config / "projects" / "Archive.json").exists()
    assert r.scaffold() == []
    # The empty template must not break discovery or change the project.
    assert next(s for s in r.load() if s.project.code == "BOH-WAVE").project.name == "BOH Wave"
    assert len(r.scaffold(overwrite=True)) == 3


def test_refresh_picks_up_new_folders(tree: tuple[Path, Path]) -> None:
    root, _ = tree
    r = repo(tree)
    assert len(r.load()) == 3
    (root / "New Project" / "MOM").mkdir(parents=True)
    assert len(r.load()) == 3  # cached
    r.refresh()
    assert "NEW-PROJECT" in {s.project.code for s in r.load()}


def test_without_onedrive_root_only_local_configs() -> None:
    r = PortfolioConfigRepository(REPO_CONFIG, None)
    assert all(not d.path for d in r.discovery_report())


def test_helpers() -> None:
    assert expand_vars("${A}/x/${MISSING_VAR_XYZ}", {"A": "root"}) == "root/x/${MISSING_VAR_XYZ}"
    assert project_code_for(" GGO Online Bidding ") == "GGO-ONLINE-BIDDING"


def test_shipped_config_is_valid() -> None:
    r = PortfolioConfigRepository(REPO_CONFIG, None)
    assert isinstance(r.portfolio(), PortfolioModel)
    rules = r.rules_for("ANY")
    assert len(rules) == 23
    assert rules["R17"].settings.params["signals"] == rules["R16"].settings.params["signals"]
    for path in sorted((REPO_CONFIG / "projects").glob("*.json")):
        ProjectConfigModel.model_validate(json.loads(path.read_text(encoding="utf-8-sig")))
