"""Read-only Microsoft Graph (OneDrive / SharePoint) file provider.

Paths use the form ``graph://<folder path inside the drive>``. Requires an Entra ID app
registration with **Files.Read.All** (application) permission and admin consent. Only GET
requests are issued against Graph; the token request is the only POST.
"""

from __future__ import annotations

import fnmatch
import hashlib
import time
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx

from app.application.dto import SourceFile
from app.application.interfaces import SourceUnavailableError

GRAPH_PREFIX = "graph://"
_GRAPH = "https://graph.microsoft.com/v1.0"


class GraphFileProvider:
    def __init__(
        self,
        *,
        tenant_id: str,
        client_id: str,
        client_secret: str,
        drive_id: str,
        client: httpx.Client | None = None,
    ) -> None:
        self._tenant = tenant_id
        self._client_id = client_id
        self._secret = client_secret
        self._drive = drive_id
        self._http = client or httpx.Client(timeout=60)
        self._token: str | None = None
        self._token_expiry = 0.0

    @staticmethod
    def _relative(path: str) -> str:
        return path[len(GRAPH_PREFIX):].strip("/") if path.startswith(GRAPH_PREFIX) else path.strip("/")

    def _headers(self) -> dict[str, str]:
        if self._token is None or time.time() > self._token_expiry - 60:
            response = self._http.post(
                f"https://login.microsoftonline.com/{self._tenant}/oauth2/v2.0/token",
                data={
                    "client_id": self._client_id,
                    "client_secret": self._secret,
                    "scope": "https://graph.microsoft.com/.default",
                    "grant_type": "client_credentials",
                },
            )
            if response.status_code != 200:
                raise SourceUnavailableError(f"Graph authentication failed ({response.status_code})")
            body = response.json()
            self._token = str(body["access_token"])
            self._token_expiry = time.time() + float(body.get("expires_in", 3600))
        return {"Authorization": f"Bearer {self._token}"}

    def _get(self, url: str) -> httpx.Response:
        response = self._http.get(url, headers=self._headers())
        if response.status_code == 404:
            raise FileNotFoundError(url)
        if response.status_code >= 400:
            raise SourceUnavailableError(f"Graph GET failed ({response.status_code})")
        return response

    def _item_url(self, path: str) -> str:
        rel = quote(self._relative(path))
        return f"{_GRAPH}/drives/{self._drive}/root:/{rel}"

    def folder_exists(self, folder: str) -> bool:
        try:
            item = self._get(self._item_url(folder)).json()
        except FileNotFoundError:
            return False
        return "folder" in item

    def list_files(self, folder: str, patterns: Sequence[str]) -> list[SourceFile]:
        url: str | None = f"{self._item_url(folder)}:/children?$top=200"
        files: list[SourceFile] = []
        base = self._relative(folder)
        while url:
            body = self._get(url).json()
            for item in body.get("value", []):
                name = str(item.get("name", ""))
                if "file" in item and any(fnmatch.fnmatch(name, p) for p in patterns):
                    files.append(self._to_source(item, f"{GRAPH_PREFIX}{base}/{name}"))
            url = body.get("@odata.nextLink")
        return sorted(files, key=lambda f: f.name)

    def describe(self, path: str) -> SourceFile:
        return self._to_source(self._get(self._item_url(path)).json(), path)

    def read_bytes(self, path: str) -> bytes:
        return self._get(f"{self._item_url(path)}:/content").content

    @staticmethod
    def _to_source(item: dict[str, Any], path: str) -> SourceFile:
        hashes = item.get("file", {}).get("hashes", {})
        digest = hashes.get("sha256Hash") or hashes.get("quickXorHash") or hashlib.sha256(
            f"{item.get('id')}:{item.get('eTag')}".encode()
        ).hexdigest()
        modified = datetime.fromisoformat(str(item["lastModifiedDateTime"]).replace("Z", "+00:00"))
        return SourceFile(path, str(item.get("name")), str(digest).lower(), int(item.get("size", 0)), modified)


class RoutingFileProvider:
    """Routes ``graph://`` paths to Graph and everything else to the local provider."""

    def __init__(self, local: Any, graph: GraphFileProvider | None = None) -> None:
        self._local = local
        self._graph = graph

    def _pick(self, path: str) -> Any:
        if path.startswith(GRAPH_PREFIX):
            if self._graph is None:
                raise SourceUnavailableError("Graph path configured but Graph credentials are not set")
            return self._graph
        return self._local

    def folder_exists(self, folder: str) -> bool:
        return bool(self._pick(folder).folder_exists(folder))

    def list_files(self, folder: str, patterns: Sequence[str]) -> list[SourceFile]:
        result: list[SourceFile] = self._pick(folder).list_files(folder, patterns)
        return result

    def describe(self, path: str) -> SourceFile:
        result: SourceFile = self._pick(path).describe(path)
        return result

    def read_bytes(self, path: str) -> bytes:
        result: bytes = self._pick(path).read_bytes(path)
        return result
