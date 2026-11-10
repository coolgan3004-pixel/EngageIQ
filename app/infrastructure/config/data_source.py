"""Which projects root is active: the OneDrive folder chosen in the UI, or the latest uploaded ZIP.

Stored in ``<data_dir>/data_source.json`` (EngageIQ's own working data, never in OneDrive).
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Literal

SourceMode = Literal["onedrive", "upload"]


@dataclass(frozen=True)
class DataSource:
    mode: SourceMode = "onedrive"
    onedrive_root: str | None = None
    upload_root: str | None = None
    upload_name: str | None = None
    uploaded_at: str | None = None
    changed_at: str | None = None

    @property
    def active_root(self) -> str | None:
        return self.upload_root if self.mode == "upload" else self.onedrive_root


class DataSourceStore:
    def __init__(self, path: Path, default_onedrive_root: str | None = None) -> None:
        self._path = path
        self._default = default_onedrive_root

    @property
    def path(self) -> Path:
        return self._path

    def get(self) -> DataSource:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return DataSource(onedrive_root=self._default)
        source = DataSource(
            mode="upload" if raw.get("mode") == "upload" and raw.get("upload_root") else "onedrive",
            onedrive_root=raw.get("onedrive_root") or self._default,
            upload_root=raw.get("upload_root"),
            upload_name=raw.get("upload_name"),
            uploaded_at=raw.get("uploaded_at"),
            changed_at=raw.get("changed_at"),
        )
        return source

    def save(self, source: DataSource) -> DataSource:
        source = replace(source, changed_at=datetime.now().astimezone().isoformat(timespec="seconds"))
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self._path.parent, prefix=".data_source.", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(asdict(source), handle, indent=2)
        os.replace(tmp, self._path)
        return source

    def use_onedrive(self, root: str) -> DataSource:
        return self.save(replace(self.get(), mode="onedrive", onedrive_root=root))

    def use_upload(self, root: str, name: str) -> DataSource:
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        return self.save(replace(self.get(), mode="upload", upload_root=root, upload_name=name, uploaded_at=now))

    def activate(self, mode: SourceMode) -> DataSource:
        return self.save(replace(self.get(), mode=mode))
