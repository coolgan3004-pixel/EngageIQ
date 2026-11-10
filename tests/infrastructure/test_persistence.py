from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.application.dto import ProjectSources, StatusMapping
from app.domain.entities import Resource, SprintMembership
from app.domain.enums import WorkState
from app.infrastructure.files.local_provider import LocalFileProvider
from app.infrastructure.persistence.database import create_db_engine, create_schema, session_factory
from app.infrastructure.persistence.history_repository import SqlHistoryRepository
from app.infrastructure.persistence.models import ProjectResourceRow, SprintRow
from tests.builders import item, project, sprint

D1, D2, D3 = date(2025, 3, 3), date(2025, 3, 4), date(2025, 3, 7)


@pytest.fixture()
def sessions() -> Iterator[sessionmaker[Session]]:
    engine = create_db_engine("sqlite://")
    create_schema(engine)
    yield session_factory(engine)
    engine.dispose()


def _sources(**kw: object) -> ProjectSources:
    return ProjectSources(project(**kw), StatusMapping({}))


def test_original_commitment_is_preserved(sessions: sessionmaker[Session]) -> None:
    repo = SqlHistoryRepository(sessions)
    repo.upsert_project(_sources(), D1)
    repo.save_sprints("TST", [sprint(committed_points=20)], D1)
    repo.save_sprints("TST", [sprint(committed_points=26)], D2)
    with sessions() as s:
        row = s.scalars(select(SprintRow)).one()
        assert (row.original_committed_points, row.committed_points) == (20, 26)


def test_status_since_tracks_first_observation(sessions: sessionmaker[Session]) -> None:
    repo = SqlHistoryRepository(sessions)
    repo.upsert_project(_sources(), D1)
    assert repo.observe_work_items("TST", [item("1")], D1) == {"1": D1}
    assert repo.observe_work_items("TST", [item("1")], D2) == {"1": D1}
    changed = item("1", WorkState.IN_TESTING)
    assert repo.observe_work_items("TST", [changed], D3) == {"1": D3}


def test_memberships_round_trip(sessions: sessionmaker[Session]) -> None:
    repo = SqlHistoryRepository(sessions)
    repo.upsert_project(_sources(), D1)
    m = SprintMembership("1", "s5", "S5", date(2025, 2, 28), WorkState.IN_PROGRESS)
    repo.save_memberships("TST", [m], D1)
    repo.save_memberships("TST", [replace(m, state=WorkState.IN_TESTING)], D2)
    assert repo.load_memberships("TST") == [replace(m, state=WorkState.IN_TESTING)]


def test_assignment_history_is_kept(sessions: sessionmaker[Session]) -> None:
    repo = SqlHistoryRepository(sessions)
    repo.upsert_project(_sources(), D1)
    p = project()
    changed = replace(p, resources=(replace(p.resources[0], allocation_pct=50), p.resources[1]))
    repo.upsert_project(ProjectSources(changed, StatusMapping({})), D2)
    with sessions() as s:
        rows = s.scalars(select(ProjectResourceRow).order_by(ProjectResourceRow.id)).all()
    raj = [r for r in rows if r.resource_id == rows[0].resource_id]
    assert [(r.allocation_pct, r.active_to) for r in raj] == [(100, D2), (50, None)]
    removed = [r for r in rows if r.resource_id == rows[2].resource_id]
    assert removed[0].active_to == D2  # srini no longer assigned


def test_global_resource_identity_across_projects(sessions: sessionmaker[Session]) -> None:
    repo = SqlHistoryRepository(sessions)
    repo.upsert_project(_sources(), D1)
    repo.upsert_project(_sources(code="TWO", resources=(Resource("raj", "Raj Kumar"),)), D1)
    with sessions() as s:
        assignments = s.scalars(select(ProjectResourceRow)).all()
    raj_ids = {a.resource_id for a in assignments if a.project_id in (1, 2)}
    assert len([a for a in assignments if a.resource_id == min(raj_ids)]) == 2


def test_local_file_provider_is_read_only_and_hashes(tmp_path: Path) -> None:
    folder = tmp_path / "MOM" / "2025-03"
    folder.mkdir(parents=True)
    (folder / "2025-03-07.txt").write_text("1.Raj - working", encoding="utf-8")
    (folder / "~$lock.txt").write_text("x", encoding="utf-8")
    provider = LocalFileProvider()
    files = provider.list_files(str(tmp_path / "MOM"), ["*.txt"])
    assert [f.name for f in files] == ["2025-03-07.txt"]
    assert len(files[0].sha256) == 64
    assert provider.read_bytes(files[0].path) == b"1.Raj - working"
    assert not provider.folder_exists(str(tmp_path / "missing"))
