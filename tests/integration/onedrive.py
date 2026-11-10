"""Temporary OneDrive tree + container for integration tests (never the real folder or database)."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl
from pydantic import SecretStr

from app.bootstrap import Container, build_container
from app.infrastructure.config.settings import Settings
from app.presentation.api.security import IDENTITY_HEADER, issue_identity

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"
IDENTITY_SECRET = "test-identity-secret-0123456789abcdef"
ADMIN = "admin@relevantz.com"


def identity(email: str = ADMIN, *, name: str | None = None, local: bool = False,
             since: int | None = None) -> dict[str, str]:
    """Header the dashboard sends for a signed-in user (``since``: when the session was opened)."""
    return {IDENTITY_HEADER: issue_identity(email, IDENTITY_SECRET, name=name, local=local, lifetime=300,
                                            since=since)}

STANDUP = "1.Raj - absent\n2.Kalai - Working on #102\n3.Srini - Working on #100\n"
REMARKS = ("Peer CRC: 8 | Onsite CRC: 4 | Client CRC: 2 | Bouncebacks: 6 | Internal Defects: 1 | "
           "External Defects: 1")


def write_metrics_workbook(path: Path) -> Path:
    wb = openpyxl.Workbook()
    dash = wb.active
    assert dash is not None
    dash.title = "Dashboard"
    dash.append(["Current Sprint", "TST Sprint 5", "Users",
                 "raj.kumar@corp.com; kalaivani.v@corp.com; srinivasu.p@corp.com"])
    dash.append(["Sprint #", "Sprint Start Date", "Sprint End Date", "Assigned", "Completed", "Remarks",
                 "Unplanned Leaves", "Planned Leave", "Data sanity Audit Status"])
    dash.append(["TST Sprint 4", datetime(2025, 2, 17), datetime(2025, 2, 28), 20, 18,
                 "Peer CRC: 1 | Bouncebacks: 0 | External Defects: 0", "", None, "Done"])
    dash.append(["TST Sprint 5", datetime(2025, 3, 3), datetime(2025, 3, 14), 25, None, REMARKS,
                 "Raj - 1", None, None])
    status = wb.create_sheet("TST Sprint 5-Status")
    status.append(["S.No", "Sprint", "Developer", "Story ID", "Description", "Status", "Estimated(sp)"])
    status.append([1, "TST Sprint 5", "Srini", 100, "Login", "Story Being Tested", 5])
    status.append([2, "TST Sprint 5", "Raj", 101, "Search", "Story Being Developed", 12])
    status.append([3, "TST Sprint 5", "Kalai", 102, "Reports", "Story Approved", 8])
    wb.save(path)
    return path


def build_tree(tmp_path: Path, mom_days: tuple[str, ...] = ("10", "11", "12")) -> tuple[Path, Path]:
    root = tmp_path / "OneDrive"
    tst = root / "TST"
    (tst / "MOM").mkdir(parents=True)
    write_metrics_workbook(tst / "TST - Sprint Metrics.xlsx")
    for day in mom_days:
        (tst / "MOM" / f"TST-mom-{day}-Mar-2025.txt").write_text(STANDUP, encoding="utf-8")
    (tst / "Configuration.json").write_text(json.dumps({"projectName": "Test Project",
                                                       "deliveryManager": "Dee"}), encoding="utf-8")
    brk = root / "BRK"
    brk.mkdir()
    (brk / "Configuration.json").write_text(
        json.dumps({"sources": {"workbook": str(tmp_path / "missing - Sprint Metrics.xlsx")}}), encoding="utf-8")
    archive = root / "Archive"
    archive.mkdir()
    write_metrics_workbook(archive / "Old - Sprint Metrics.xlsx")

    config = tmp_path / "config"
    (config / "projects").mkdir(parents=True)
    (config / "rules.yaml").write_text((REPO_CONFIG / "rules.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (config / "portfolio.yaml").write_text("exclude_folders: [Archive]\n", encoding="utf-8")
    return root, config


def make_container(tmp_path: Path, today: date, **kw: Any) -> Container:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        config_dir=tmp_path / "config",
        onedrive_root=str(tmp_path / "OneDrive"),
        database_url=f"sqlite:///{(tmp_path / 'engageiq.db').as_posix()}",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path / "data",
        today=today,
        graph_tenant_id=None,
        graph_client_id=None,
        graph_client_secret=None,
        graph_drive_id=None,
        **{"api_key": None, "identity_secret": SecretStr(IDENTITY_SECRET), "admin_emails": ADMIN,
           "allowed_domains": "relevantz.com", **kw},
    )
    return build_container(settings, use_migrations=True)
