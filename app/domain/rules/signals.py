"""Phrase-based signal detection over standup statements (no AI).

Phrases live in ``config/rules.yaml`` (R16 ``params.signals``), so the manager can teach the
system new wording without code changes. Matching runs at rule-evaluation time, so phrase edits
apply to already-ingested MOMs on the next sync.

Pattern syntax (case-insensitive, matched within one sentence):
  ``waiting for * clarification``  - ``*`` matches up to ~6 words
  ``re:<regex>``                    - raw regular expression
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.domain.entities import MeetingRisk, MeetingStatement, StandupMeeting
from app.domain.enums import RiskCategory, RiskSeverity

_APOSTROPHES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})
_WILDCARD = r"(?:[^.;]{0,60}?)"
_DIGITS = re.compile(r"(\d{3,})$")


def _compile(pattern: str) -> re.Pattern[str]:
    if pattern.startswith("re:"):
        return re.compile(pattern[3:], re.IGNORECASE)
    parts = [re.escape(p.strip()) for p in pattern.split("*")]
    body = _WILDCARD.join(p.replace(r"\ ", r"\s+") for p in parts if p) or re.escape(pattern)
    prefix = r"\b" if re.match(r"\w", pattern) else ""
    suffix = r"\b" if re.search(r"\w$", pattern) else ""
    return re.compile(prefix + body + suffix, re.IGNORECASE)


def normalize_sentence(text: str) -> str:
    return re.sub(r"\s+", " ", text.translate(_APOSTROPHES)).strip()


def item_key(ref: str) -> str:
    """'MCS-1346', '#1346' and '1346' all identify item 1346."""
    match = _DIGITS.search(ref.strip())
    return match.group(1) if match else ref.strip().upper()


@dataclass(frozen=True)
class SignalDefinition:
    category: RiskCategory
    severity: RiskSeverity
    label: str
    patterns: tuple[re.Pattern[str], ...]
    phrases: tuple[str, ...]


@dataclass(frozen=True)
class SignalMatch:
    statement: MeetingStatement
    definition: SignalDefinition
    phrase: str

    def to_risk(self) -> MeetingRisk:
        who = f"{self.statement.person}: " if self.statement.person else ""
        text = self.statement.text if len(self.statement.text) <= 140 else self.statement.text[:137] + "..."
        return MeetingRisk(
            category=self.definition.category,
            summary=f"{self.definition.label} - {who}{text}",
            severity=self.definition.severity,
            quote=self.statement.text,
            owner=self.statement.person,
            owner_key=self.statement.resource_key,
            item_refs=tuple(item_key(r) for r in self.statement.item_refs),
        )


class SignalCatalog:
    """Ordered signal definitions; the first matching definition wins for a sentence."""

    def __init__(self, definitions: Sequence[SignalDefinition], ignore: Sequence[str] = ()) -> None:
        self.definitions = tuple(definitions)
        self._ignore = tuple(_compile(p) for p in ignore)

    @classmethod
    def from_params(cls, params: Mapping[str, Any]) -> SignalCatalog:
        definitions: list[SignalDefinition] = []
        for category, spec in dict(params.get("signals", {})).items():
            phrases = tuple(str(p) for p in spec.get("phrases", []))
            if not phrases:
                continue
            definitions.append(
                SignalDefinition(
                    category=RiskCategory(category),
                    severity=RiskSeverity(str(spec.get("severity", "medium"))),
                    label=str(spec.get("label", category.replace("_", " ").capitalize())),
                    patterns=tuple(_compile(p) for p in phrases),
                    phrases=phrases,
                )
            )
        return cls(definitions, [str(p) for p in params.get("ignore", [])])

    def match(self, statement: MeetingStatement) -> SignalMatch | None:
        text = normalize_sentence(statement.text)
        if any(p.search(text) for p in self._ignore):
            return None
        for definition in self.definitions:
            for pattern, phrase in zip(definition.patterns, definition.phrases, strict=True):
                if pattern.search(text):
                    return SignalMatch(statement, definition, phrase)
        return None

    def matches(self, meeting: StandupMeeting) -> list[SignalMatch]:
        found = (self.match(s) for s in meeting.statements)
        return [m for m in found if m is not None]

    def risks(self, meeting: StandupMeeting) -> list[MeetingRisk]:
        """One risk per anchor (first sentence wins) so a day's repeated wording is one alert."""
        unique: dict[str, MeetingRisk] = {}
        for match in self.matches(meeting):
            risk = match.to_risk()
            unique.setdefault(risk.anchor, risk)
        return list(unique.values())
