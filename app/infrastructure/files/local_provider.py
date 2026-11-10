from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from app.application.dto import SourceFile

_CHUNK = 1024 * 1024


class LocalFileProvider:
    """Read-only access to a locally synchronised OneDrive folder. Never writes or moves files."""

    def folder_exists(self, folder: str) -> bool:
        return Path(folder).is_dir()

    def list_files(self, folder: str, patterns: Sequence[str]) -> list[SourceFile]:
        root = Path(folder)
        if not root.is_dir():
            raise FileNotFoundError(folder)
        seen: dict[Path, SourceFile] = {}
        for pattern in patterns:
            for path in root.rglob(pattern):
                if path.is_file() and not path.name.startswith(("~$", ".")):
                    seen.setdefault(path, self.describe(str(path)))
        return sorted(seen.values(), key=lambda f: f.name)

    def describe(self, path: str) -> SourceFile:
        file = Path(path)
        stat = file.stat()
        digest = hashlib.sha256()
        with file.open("rb") as handle:
            while chunk := handle.read(_CHUNK):
                digest.update(chunk)
        return SourceFile(
            path=str(file),
            name=file.name,
            sha256=digest.hexdigest(),
            size=stat.st_size,
            modified_at=datetime.fromtimestamp(stat.st_mtime).astimezone(),
        )

    def read_bytes(self, path: str) -> bytes:
        with Path(path).open("rb") as handle:
            return handle.read()
