from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from app.infrastructure.config.data_source import DataSourceStore
from app.infrastructure.files.upload_store import UploadError, UploadLimits, UploadStore, find_projects_root

PATTERNS = ["* - Sprint Metrics.xlsx"]


def _zip(entries: dict[str, bytes]) -> io.BytesIO:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    buffer.seek(0)
    return buffer


def test_extracts_projects_and_finds_root_inside_parent_folder(tmp_path: Path) -> None:
    store = UploadStore(tmp_path / "uploads")
    archive = _zip({
        "GP_Sprint Metrics - Team/MCS/MCS - Sprint Metrics.xlsx": b"x",
        "GP_Sprint Metrics - Team/MCS/MOM-Transcript/Nov/MCS-mom-05-Nov-2026.txt": b"minutes",
        "GP_Sprint Metrics - Team/GGO Web/GGO Web - Sprint Metrics.xlsx": b"x",
        "GP_Sprint Metrics - Team/GGO Web/run.exe": b"MZ",          # not an allowed type
        "GP_Sprint Metrics - Team/GGO Web/~$GGO Web - Sprint Metrics.xlsx": b"lock",
        "__MACOSX/GP_Sprint Metrics - Team/._MCS": b"",
    })
    result = store.extract(archive, "GP Metrics.zip", PATTERNS)
    assert result.projects_root.name == "GP_Sprint Metrics - Team"
    assert sorted(p.name for p in result.projects_root.iterdir()) == ["GGO Web", "MCS"]
    assert result.files == 3 and result.skipped == 3
    assert not (result.projects_root / "GGO Web" / "run.exe").exists()
    assert result.folder.parent == tmp_path / "uploads"


@pytest.mark.parametrize("bad", ["../evil.txt", "MCS/../../evil.txt", "/etc/evil.txt", "C:/evil.txt",
                                 "MCS\\..\\..\\evil.txt"])
def test_rejects_path_traversal(tmp_path: Path, bad: str) -> None:
    store = UploadStore(tmp_path / "uploads")
    with pytest.raises(UploadError, match="Unsafe"):
        store.extract(_zip({"MCS/MCS - Sprint Metrics.xlsx": b"x", bad: b"x"}), "a.zip", PATTERNS)
    assert not (tmp_path / "evil.txt").exists()
    assert list((tmp_path / "uploads").iterdir()) == []  # partial extraction removed


def test_rejects_zip_bombs_and_too_many_files(tmp_path: Path) -> None:
    small = UploadStore(tmp_path / "u1", limits=UploadLimits(max_extracted_bytes=1000))
    with pytest.raises(UploadError, match="expands beyond"):
        small.extract(_zip({"MCS/MCS - Sprint Metrics.xlsx": b"\0" * 5000}), "bomb.zip", PATTERNS)
    few = UploadStore(tmp_path / "u2", limits=UploadLimits(max_files=1))
    with pytest.raises(UploadError, match="limit is 1"):
        few.extract(_zip({"A/A - Sprint Metrics.xlsx": b"x", "B/B - Sprint Metrics.xlsx": b"x"}), "x.zip", PATTERNS)


def test_rejects_non_zip_and_archives_without_projects(tmp_path: Path) -> None:
    store = UploadStore(tmp_path / "uploads")
    with pytest.raises(UploadError, match="not a valid .zip"):
        store.extract(io.BytesIO(b"not a zip"), "x.zip", PATTERNS)
    with pytest.raises(UploadError, match="No project folders"):
        store.extract(_zip({"notes/readme.txt": b"hi"}), "x.zip", PATTERNS)
    with pytest.raises(UploadError, match="no sprint metrics"):
        store.extract(_zip({"MCS/tool.exe": b"x"}), "x.zip", PATTERNS)


def test_keeps_only_the_newest_uploads(tmp_path: Path) -> None:
    base = tmp_path / "uploads"
    for name in ("20250101-000000-a", "20250102-000000-b", "20250103-000000-c"):
        (base / name).mkdir(parents=True)
    store = UploadStore(base, keep=2)
    result = store.extract(_zip({"MCS/MCS - Sprint Metrics.xlsx": b"x"}), "new.zip", PATTERNS)
    remaining = sorted(p.name for p in base.iterdir())
    assert remaining == ["20250103-000000-c", result.folder.name]


def test_find_projects_root_at_top_level(tmp_path: Path) -> None:
    (tmp_path / "MCS").mkdir()
    (tmp_path / "MCS" / "MCS - Sprint Metrics.xlsx").write_bytes(b"x")
    assert find_projects_root(tmp_path, PATTERNS) == tmp_path


def test_data_source_store_round_trip(tmp_path: Path) -> None:
    store = DataSourceStore(tmp_path / "data_source.json", default_onedrive_root="D:/OneDrive")
    assert store.get().mode == "onedrive" and store.get().active_root == "D:/OneDrive"
    store.use_onedrive("E:/Team")
    store.use_upload("C:/data/uploads/1/root", "GP.zip")
    current = store.get()
    assert current.mode == "upload" and current.active_root == "C:/data/uploads/1/root"
    assert current.upload_name == "GP.zip" and current.onedrive_root == "E:/Team" and current.changed_at
    assert store.activate("onedrive").active_root == "E:/Team"
    (tmp_path / "data_source.json").write_text("{broken", encoding="utf-8")
    assert store.get().active_root == "D:/OneDrive"  # corrupt file falls back to the default
