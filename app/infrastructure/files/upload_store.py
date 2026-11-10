"""Safe extraction of an uploaded ZIP (one folder per project, same layout as OneDrive).

Defends against zip-slip (absolute / ``..`` paths), zip bombs (byte-counted copy with limits),
oversized archives and unexpected file types. Everything is written under
``<data_dir>/uploads/<timestamp>-<name>/``; only the newest ``keep`` uploads are retained.
"""

from __future__ import annotations

import fnmatch
import re
import shutil
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import IO

ALLOWED_EXTENSIONS = frozenset({".xlsx", ".xlsm", ".xls", ".txt", ".json", ".csv", ".md", ".docx", ".vtt"})
_SKIP_PARTS = {"__MACOSX", ".DS_Store", "Thumbs.db", "desktop.ini"}
_SLUG = re.compile(r"[^A-Za-z0-9._-]+")
_CHUNK = 1024 * 1024


class UploadError(ValueError):
    """The upload is not a usable projects archive (message is safe to show to the user)."""


@dataclass(frozen=True)
class ExtractedUpload:
    folder: Path         # where the archive was extracted
    projects_root: Path  # folder whose sub-folders are the projects
    name: str
    files: int
    skipped: int


@dataclass(frozen=True)
class UploadLimits:
    max_files: int = 20000
    max_extracted_bytes: int = 2000 * 1024 * 1024


class UploadStore:
    def __init__(self, base: Path, *, keep: int = 3, limits: UploadLimits = UploadLimits()) -> None:
        self._base = base
        self._keep = max(1, keep)
        self._limits = limits

    @property
    def base(self) -> Path:
        return self._base

    def extract(self, archive: IO[bytes], original_name: str, workbook_patterns: Sequence[str]) -> ExtractedUpload:
        if not zipfile.is_zipfile(archive):
            raise UploadError("The file is not a valid .zip archive.")
        archive.seek(0)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        stem = _SLUG.sub("_", Path(original_name).stem).strip("_")[:60] or "upload"
        target = self._base / f"{stamp}-{stem}"
        target.mkdir(parents=True, exist_ok=False)
        try:
            files, skipped = self._extract_into(archive, target)
            if files == 0:
                raise UploadError("The archive contains no sprint metrics or MOM files (.xlsx / .txt).")
            root = find_projects_root(target, workbook_patterns)
            if root is None:
                raise UploadError(
                    "No project folders found. Expected one folder per project, each containing its "
                    f"sprint metrics workbook ({', '.join(workbook_patterns)}).")
        except BaseException:
            shutil.rmtree(target, ignore_errors=True)
            raise
        self._prune(keep_also=target)
        return ExtractedUpload(target, root, original_name, files, skipped)

    def _extract_into(self, archive: IO[bytes], target: Path) -> tuple[int, int]:
        resolved_target = target.resolve()
        total = files = skipped = 0
        with zipfile.ZipFile(archive) as zf:
            members = [m for m in zf.infolist() if not m.is_dir()]
            if len(members) > self._limits.max_files:
                raise UploadError(f"The archive has {len(members)} files; the limit is {self._limits.max_files}.")
            for member in members:
                if member.flag_bits & 0x1:
                    raise UploadError("Encrypted archives are not supported.")
                relative = _safe_relative(member.filename)
                if relative is None or Path(relative.name).suffix.lower() not in ALLOWED_EXTENSIONS:
                    skipped += 1
                    continue
                destination = (target / Path(*relative.parts)).resolve()
                if not destination.is_relative_to(resolved_target):
                    raise UploadError(f"Unsafe path in archive: {member.filename}")
                destination.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as source, open(destination, "wb") as sink:
                    while chunk := source.read(_CHUNK):
                        total += len(chunk)
                        if total > self._limits.max_extracted_bytes:
                            raise UploadError("The archive expands beyond the allowed size.")
                        sink.write(chunk)
                files += 1
        return files, skipped

    def _prune(self, keep_also: Path) -> None:
        older = sorted((p for p in self._base.iterdir() if p.is_dir() and p != keep_also),
                       key=lambda p: p.name, reverse=True)
        for folder in older[self._keep - 1:]:
            shutil.rmtree(folder, ignore_errors=True)

    def remove(self, folder: Path) -> None:
        if folder.resolve().is_relative_to(self._base.resolve()):
            shutil.rmtree(folder, ignore_errors=True)


def _safe_relative(name: str) -> PurePosixPath | None:
    """Archive member path made relative and checked; None for entries to skip."""
    cleaned = name.replace("\\", "/")
    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        raise UploadError(f"Unsafe absolute path in archive: {name}")
    path = PurePosixPath(cleaned)
    if any(part == ".." for part in path.parts):
        raise UploadError(f"Unsafe path in archive: {name}")
    if any(part in _SKIP_PARTS or part.startswith("~$") for part in path.parts):
        return None
    return path if path.parts else None


def _has_workbook(folder: Path, patterns: Sequence[str]) -> bool:
    try:
        return any(
            f.is_file() and any(fnmatch.fnmatch(f.name.lower(), p.lower()) for p in patterns)
            for f in folder.iterdir()
        )
    except OSError:
        return False


def find_projects_root(folder: Path, patterns: Sequence[str], depth: int = 3) -> Path | None:
    """The folder whose sub-folders contain the sprint metrics workbooks. Zips are often created
    from a parent folder ("GP_Sprint Metrics - Team/<Project>/...") or from inside it."""
    subdirs = [p for p in folder.iterdir() if p.is_dir()]
    if any(_has_workbook(d, patterns) for d in subdirs):
        return folder
    if depth > 0:
        for sub in sorted(subdirs):
            found = find_projects_root(sub, patterns, depth - 1)
            if found is not None:
                return found
    return None
