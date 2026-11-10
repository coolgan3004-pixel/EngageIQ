"""Decode MOM files into plain text.

The GP MOM files are Microsoft Teams chat-message exports: a JSON list of Graph ``chatMessage``
objects whose ``body.content`` is HTML. Older files are raw HTML; some are plain text.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
from typing import Any

_HYPHENS = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u00a0": " ", "\u202f": " "})
_BLOCK = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "table", "blockquote"}
_MULTI_BLANK = re.compile(r"\n{3,}")
_SPACES = re.compile(r"[ \t]+")


@dataclass(frozen=True)
class MomDocument:
    text: str
    created_at: datetime | None = None
    author: str | None = None
    source_format: str = "text"


class _HtmlToText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._lists: list[list[int]] = []  # stack of [is_ordered, counter]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br":
            self.parts.append("\n")
        elif tag in _BLOCK:
            self.parts.append("\n")
        elif tag in ("ol", "ul"):
            self._lists.append([1 if tag == "ol" else 0, 0])
            self.parts.append("\n")
        elif tag == "li":
            indent = "  " * max(len(self._lists) - 1, 0)
            if self._lists and self._lists[-1][0]:
                self._lists[-1][1] += 1
                self.parts.append(f"\n{indent}{self._lists[-1][1]}. ")
            else:
                self.parts.append(f"\n{indent}- ")
        elif tag in ("td", "th"):
            self.parts.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("ol", "ul") and self._lists:
            self._lists.pop()
            self.parts.append("\n")
        elif tag in _BLOCK or tag == "li":
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_to_text(markup: str) -> str:
    parser = _HtmlToText()
    parser.feed(markup)
    parser.close()
    return normalize_text("".join(parser.parts))


def normalize_text(text: str) -> str:
    text = html.unescape(text).translate(_HYPHENS)
    lines = [_SPACES.sub(" ", line).strip() for line in text.splitlines()]
    return _MULTI_BLANK.sub("\n\n", "\n".join(lines)).strip()


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def decode_mom(raw: str) -> MomDocument:
    stripped = raw.lstrip("\ufeff").strip()
    if stripped.startswith(("[", "{")):
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError:
            data = None
        if data is not None:
            messages = data if isinstance(data, list) else [data]
            messages = [m for m in messages if isinstance(m, dict)]
            messages.sort(key=lambda m: str(m.get("createdDateTime", "")))
            bodies: list[str] = []
            for message in messages:
                if message.get("messageType", "message") != "message":
                    continue
                body = message.get("body") or {}
                content = str(body.get("content", ""))
                is_html = str(body.get("contentType", "html")).lower() == "html"
                bodies.append(html_to_text(content) if is_html else normalize_text(content))
            first = messages[0] if messages else {}
            author = (((first.get("from") or {}).get("user") or {}).get("displayName")) if first else None
            return MomDocument(
                text="\n\n".join(b for b in bodies if b),
                created_at=_parse_dt(first.get("createdDateTime")),
                author=str(author) if author else None,
                source_format="teams_json",
            )
    if re.search(r"<(h\d|p|li|ol|ul|br|div|strong)\b", stripped[:2000], re.IGNORECASE):
        return MomDocument(html_to_text(stripped), source_format="html")
    return MomDocument(normalize_text(stripped), source_format="text")
