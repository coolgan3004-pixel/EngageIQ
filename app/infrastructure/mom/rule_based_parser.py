"""Deterministic MOM (standup minutes) parser.

Supports three styles found in practice:
1. Structured template (``Date:``, ``Absent:``, ``Updates:``, ``Action Items:``, ``Decisions:``)
2. Numbered "Name - update" lines plus a summary block ("not attended - 1 - Satish", "PTO - 1 - X")
3. Free sentences ("Raj absent today. Suresh blocked on database access.")

Guarantees: names are validated against the project roster; a person who is not mentioned
is NOT_MENTIONED (never absent); lines that look like secrets/tokens are dropped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

from app.application.interfaces import SourceParseError, StaleSourceError
from app.domain.entities import (
    ActionItem,
    AttendanceEntry,
    MeetingStatement,
    Project,
    Resource,
    StandupMeeting,
    StandupUpdate,
    normalize_name,
)
from app.domain.enums import AttendanceStatus
from app.infrastructure.mom.teams_export import decode_mom

_FILE_DATE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(\d{4})[-_.](\d{2})[-_.](\d{2})"), "ymd"),
    (re.compile(r"(\d{2})[-_.](\d{2})[-_.](\d{4})"), "dmy"),
    (re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)"), "ymd"),
)
_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_NAMED_MONTH_DATE = re.compile(r"(?<!\d)(\d{1,2})[-_ .]([A-Za-z]{3,9})[-_ .,]+(\d{4})(?!\d)")
_TEXT_DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d %b %Y", "%d %B %Y", "%b %d, %Y")
_SECRET = re.compile(r"[A-Za-z0-9+/=_\-]{32,}")
_ITEM_REF = re.compile(r"#\s?(\d{3,})|\b([A-Z][A-Z0-9]{1,9}-\d+)\b|\b(?:story|defect|task|bug)\s+(\d{3,})\b", re.IGNORECASE)
_LEAVE = re.compile(
    r"\b(pto|on leave|leave|vacation|holiday|ooo|out of office|comp ?off|day off|planned leave)\b",
    re.IGNORECASE,
)
_HALF_DAY = re.compile(r"\b(half|first half|second half|1st half|2nd half|partial|permission|hrs?|hours?)\b", re.IGNORECASE)
_ABSENT = re.compile(
    r"\b(absent|not attended|did not attend|didn'?t attend|not joined|no show|unavailable|sick)\b",
    re.IGNORECASE,
)
_BLOCKER = re.compile(
    r"\b(blocked|blocker|blocking|waiting (?:on|for)|depend(?:s|ent|ency) on|stuck|impediment|"
    r"no access|access issue|pending from|on hold)\b",
    re.IGNORECASE,
)
_NO_BLOCKER = re.compile(r"^\s*(none|nil|no|na|n/a|-|no blockers?)\s*\.?\s*$", re.IGNORECASE)
_SECTION = re.compile(
    r"^\s*(date|attendees|present|absent|on leave|leave|pto|updates|action items|actions|"
    r"decisions|risks|blockers)\s*:\s*(.*)$",
    re.IGNORECASE,
)
_PERSON_LINE = re.compile(
    r"^\s*(?:[-*\u2022]|\d{1,2}\s*[.)])?\s*(?P<name>[A-Za-z][A-Za-z .']{0,40}?)\s*"
    r"(?:\||-(?!\d)|:|\u2013|\u2014)\s*(?P<text>.+)$"
)
_SUMMARY = re.compile(
    r"^\s*(?:\d{1,2}\s*[.)]\s*)?(?:how many\s+)?(?P<kind>not attended|missed|absent|on leave|permissions?|"
    r"pto(?:\s*\([^)]*\))?|leave)\s*(?:[-\u2013\u2014:]+)\s*(?P<value>.*)$",
    re.IGNORECASE,
)
_IMPEDIMENT = re.compile(
    r"^\s*(?:\d{1,2}\s*[.)]\s*)?any impediments?[^-\u2013\u2014:]*[-\u2013\u2014:]+\s*(?P<value>.*)$",
    re.IGNORECASE,
)
_CONDUCTED = re.compile(r"stand-?up conducted\??\s*[-\u2013\u2014:]+\s*(yes|no)", re.IGNORECASE)
_PENDING_FROM = re.compile(
    r"^(?P<what>.+?)\s+(?:is\s+)?pending\s+(?:from|with|on)\s+(?P<who>[A-Za-z][A-Za-z ]{0,40})$",
    re.IGNORECASE,
)
_FIELD = re.compile(r"\|\s*(owner|due|status|today|yesterday|blocker)\s*:\s*([^|]*)", re.IGNORECASE)
_DONE_MARK = re.compile(r"^\s*[-*]?\s*\[(x|X)\]")
_NAME_SPLIT = re.compile(r"\s*(?:,|;|/|&|\band\b|\s-\s)\s*", re.IGNORECASE)
_PAREN = re.compile(r"\(([^)]*)\)")
_RANK = {
    AttendanceStatus.NOT_MENTIONED: 0,
    AttendanceStatus.PRESENT: 1,
    AttendanceStatus.MISSED_STANDUP: 2,
    AttendanceStatus.UNCERTAIN: 3,
    AttendanceStatus.PARTIAL_LEAVE: 4,
    AttendanceStatus.ABSENT: 5,
    AttendanceStatus.ON_LEAVE: 6,
}
_MAX_NAME_WORDS = 3
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+(?=[A-Z#(])")
_HEADING = re.compile(r"^[A-Za-z' ]{3,60}$")
_META_LINE = re.compile(r"^\s*(time|mode|venue|location|date)\s*:", re.IGNORECASE)
_LIST_PREFIX = re.compile(r"^\s*(?:[-*\u2022]|\d{1,2}\s*[.)])")
_NOT_NAMES = frozenset({
    "mode", "time", "date", "team", "status", "note", "notes", "agenda", "appreciations",
    "appreciation", "kudos", "remarks", "summary", "decisions", "risks", "blockers", "updates",
    "attendees", "today", "yesterday", "tomorrow", "task", "tasks", "details", "client", "internal",
    "standup", "nil", "none", "na", "testing", "development", "dev", "qa", "release", "deployment",
    "thanks", "thank you", "thanks all", "regards", "missed", "peer review", "review", "code review",
    "leave", "on leave", "permission", "absent", "present", "action items", "next steps", "follow up",
})
# Task-update verbs that start bullet lines ("- Tested GGO-15312 in TST") and are never first names.
_UPDATE_VERBS = frozenset({
    "tested", "testing", "verified", "verifying", "worked", "working", "fixed", "fixing", "completed",
    "completing", "deployed", "deploying", "created", "creating", "started", "starting", "reviewed",
    "reviewing", "analyzed", "analysed", "analyzing", "analysing", "raised", "merged", "updated", "updating",
    "attended", "discussed", "checked", "checking", "investigated", "investigating", "implemented",
    "resolved", "closed", "continued", "continue", "followed", "helped", "prepared", "moved", "picked",
    "added", "done", "will", "planned", "planning", "pending", "blocked", "waiting", "need", "needs",
})
_STANDALONE_NAME = re.compile(r"[A-Z][A-Za-z.']{1,30}(?: [A-Z][A-Za-z.']{1,30}){0,2}")
_TASK_SECTION = re.compile(r"task details|today'?s tasks?|task updates?|^updates?$", re.IGNORECASE)


def _looks_like_name(name: str) -> bool:
    words = name.split()
    return (
        1 <= len(words) <= 2
        and all(w[:1].isupper() for w in words)
        and not name.isupper()
        and name.lower() not in _NOT_NAMES
        and words[0].lower() not in _UPDATE_VERBS
        and not any(ch.isdigit() for ch in name)
    )


def _named_month_date(text: str) -> date | None:
    match = _NAMED_MONTH_DATE.search(text)
    if not match:
        return None
    month = _MONTHS.get(match.group(2)[:3].lower())
    if month is None:
        return None
    try:
        return date(int(match.group(3)), month, int(match.group(1)))
    except ValueError:
        return None


def meeting_date_from_name(file_name: str) -> date | None:
    for pattern, order in _FILE_DATE_PATTERNS:
        match = pattern.search(file_name)
        if not match:
            continue
        a, b, c = (int(g) for g in match.groups())
        try:
            return date(a, b, c) if order == "ymd" else date(c, b, a)
        except ValueError:
            continue
    return _named_month_date(file_name)


def parse_text_date(value: str) -> date | None:
    value = value.strip().rstrip(".")
    for fmt in _TEXT_DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return meeting_date_from_name(value)


def _refs(text: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(next(g for g in groups if g) for groups in _ITEM_REF.findall(text)))


def roster_mentions(project: Project, text: str) -> list[Resource]:
    """Roster members named in ``text`` (word match on name, alias or unambiguous first name)."""
    normalized = f" {normalize_name(text)} "
    first_names: dict[str, list[Resource]] = {}
    for resource in project.resources:
        first_names.setdefault(normalize_name(resource.display_name).split(" ")[0], []).append(resource)
    found: list[Resource] = []
    for resource in project.resources:
        candidates = set(resource.names())
        first = normalize_name(resource.display_name).split(" ")[0]
        if len(first_names.get(first, [])) == 1:
            candidates.add(first)
        if any(f" {c} " in normalized for c in candidates if c):
            found.append(resource)
    return found


@dataclass
class _Draft:
    project: Project
    attendance: dict[str, AttendanceEntry] = field(default_factory=dict)
    updates: dict[str, StandupUpdate] = field(default_factory=dict)
    actions: list[ActionItem] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    conducted: bool | None = None
    structured_hits: int = 0
    line_hits: int = 0
    sentence_hits: int = 0
    statements: list[MeetingStatement] = field(default_factory=list)
    last_person: Resource | None = None

    def add_statement(self, text: str, resource: Resource | None) -> None:
        for sentence in _SENTENCE_SPLIT.split(text.strip()):
            sentence = sentence.strip().strip("-\u2013\u2014 ").strip()
            if len(sentence) < 8:
                continue
            self.statements.append(
                MeetingStatement(
                    text=sentence[:400],
                    person=resource.display_name if resource else None,
                    resource_key=resource.key if resource else None,
                    item_refs=_refs(sentence),
                )
            )

    def person_key(self, resource: Resource | None, raw: str) -> str:
        return resource.key if resource else f"?{raw.strip().lower()}"

    def set_attendance(self, raw: str, status: AttendanceStatus, note: str | None = None) -> None:
        resource = self.project.resolve_person(raw)
        if resource is None:
            self.warnings.append(f"Unrecognised name '{raw.strip()}' - not matched to the roster")
        key = self.person_key(resource, raw)
        current = self.attendance.get(key)
        # Leave explains a non-attendance, and explicit absence outranks an update line.
        if current and _RANK[current.status] > _RANK[status]:
            return
        self.attendance[key] = AttendanceEntry(
            person=resource.display_name if resource else raw.strip(),
            resource_key=resource.key if resource else None,
            status=status,
            note=note,
        )

    def add_update(self, resource: Resource, text: str, blocker: str | None) -> None:
        existing = self.updates.get(resource.key)
        self.updates[resource.key] = StandupUpdate(
            person=resource.display_name,
            resource_key=resource.key,
            text=text.strip()[:500],
            blocker=(blocker[:300] if blocker else None) or (existing.blocker if existing else None),
            item_refs=tuple(dict.fromkeys((*_refs(text), *(existing.item_refs if existing else ())))),
        )


def content_date(text: str) -> date | None:
    for line in text.splitlines()[:15]:
        match = re.match(r"^\s*date\s*:?\s*(.+)$", line, re.IGNORECASE)
        if match:
            found = parse_text_date(match.group(1))
            if found:
                return found
    return None


MAX_DATE_DRIFT_DAYS = 3


def resolve_meeting_date(
    file_name: str, text: str, created_at: datetime | None
) -> tuple[date | None, list[str]]:
    """File/folder name is authoritative (the MOM pipeline files minutes per day).

    Falls back to the 'Date:' line, then the Teams message timestamp. A small mismatch (header
    not updated) is reported; a large one means the file is a stale copy and is rejected.
    """
    from_name = meeting_date_from_name(file_name)
    from_text = content_date(text)
    warnings: list[str] = []
    chosen = from_name or from_text or (created_at.date() if created_at else None)
    if from_name and from_text and from_name != from_text:
        if abs((from_name - from_text).days) > MAX_DATE_DRIFT_DAYS:
            raise StaleSourceError(
                f"stale copy - file dated {from_name:%d %b %Y} contains minutes of "
                f"{from_text:%d %b %Y}"
            )
        warnings.append(
            f"File is dated {from_name:%d %b %Y} but the minutes say {from_text:%d %b %Y}; "
            "using the file date - please check the MOM"
        )
    return chosen, warnings


class RuleBasedMOMParser:
    """Implements IMOMParser without any AI; deterministic and explainable."""

    # Bump when extraction output changes so already-ingested MOMs are re-read.
    label = "rules-v5"

    def meeting_date_hint(self, file_name: str) -> date | None:
        return meeting_date_from_name(file_name)

    def parse(
        self, text: str, *, project: Project, file_name: str, source_ref: str
    ) -> StandupMeeting:
        document = decode_mom(text)
        draft = _Draft(project)
        lines, redacted = self.safe_lines(document.text)
        if redacted:
            draft.warnings.append(f"{redacted} line(s) looked like secrets/tokens and were ignored")
        meeting_date, date_warnings = resolve_meeting_date(
            file_name, document.text, document.created_at
        )
        draft.warnings.extend(date_warnings)
        section: str | None = None
        for line in lines:
            header = _SECTION.match(line)
            if header:
                name, rest = header.group(1).lower(), header.group(2).strip()
                section = self._handle_section(draft, name, rest, meeting_date)
                continue
            if section in ("updates",) and self._structured_update(draft, line):
                continue
            if section in ("action items", "actions"):
                self._action_line(draft, line, meeting_date)
                continue
            if section == "decisions":
                cleaned = line.strip().lstrip("-*\u2022 ").strip()
                if cleaned:
                    draft.decisions.append(cleaned[:300])
                continue
            self._free_line(draft, line, meeting_date)
        if meeting_date is None:
            raise SourceParseError(
                f"Meeting date not found in file name '{file_name}' or a 'Date:' line"
            )
        actions = tuple(
            ActionItem(
                text=a.text,
                raised_on=meeting_date,
                owner=a.owner,
                owner_key=a.owner_key,
                due=a.due,
                is_closed=a.is_closed,
                source_ref=source_ref,
            )
            for a in draft.actions
        )
        return StandupMeeting(
            meeting_date=meeting_date,
            source_ref=source_ref,
            conducted=draft.conducted,
            attendance=tuple(draft.attendance.values()),
            updates=tuple(draft.updates.values()),
            action_items=actions,
            decisions=tuple(draft.decisions),
            statements=tuple(draft.statements),
            confidence=self._confidence(draft),
            warnings=tuple(dict.fromkeys(draft.warnings)),
            extractor=self.label,
        )

    @staticmethod
    def safe_lines(text: str) -> tuple[list[str], int]:
        kept: list[str] = []
        redacted = 0
        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                continue
            if _SECRET.search(line):
                redacted += 1
                continue
            kept.append(line)
        return kept, redacted

    @staticmethod
    def _confidence(draft: _Draft) -> float:
        if draft.structured_hits:
            return 0.95
        if draft.line_hits:
            return 0.85
        if draft.sentence_hits:
            return 0.6
        draft.warnings.append("No attendance or updates could be extracted")
        return 0.2

    def _names(self, value: str) -> list[tuple[str, str | None]]:
        """Split 'Satish (PTO), Raj' into [(name, note)]."""
        result: list[tuple[str, str | None]] = []
        for part in _NAME_SPLIT.split(value):
            note_match = _PAREN.search(part)
            note = note_match.group(1).strip() if note_match else None
            name = _PAREN.sub("", part)
            name = re.sub(r"[^A-Za-z .']", " ", name).strip(" .")
            if not name or name.lower() in {"nil", "none", "na", "no", "yes"}:
                continue
            result.append((name, note))
        return result

    def _handle_section(
        self, draft: _Draft, name: str, rest: str, meeting_date: date | None
    ) -> str | None:
        if name in ("absent", "on leave", "leave", "pto"):
            draft.structured_hits += 1
            for person, note in self._names(rest):
                is_leave = name != "absent" or bool(note and _LEAVE.search(note))
                status = AttendanceStatus.ON_LEAVE if is_leave else AttendanceStatus.ABSENT
                draft.set_attendance(person, status, note)
            return None
        if name in ("attendees", "present"):
            draft.structured_hits += 1
            for person, _ in self._names(rest):
                draft.set_attendance(person, AttendanceStatus.PRESENT)
            return None
        if name in ("updates", "action items", "actions", "decisions"):
            draft.structured_hits += 1
            if rest and name == "decisions":
                draft.decisions.append(rest[:300])
            return name
        return None

    def _structured_update(self, draft: _Draft, line: str) -> bool:
        if "|" not in line:
            return False
        head = line.split("|", 1)[0].strip().lstrip("-*\u2022 ").strip()
        resource = draft.project.resolve_person(head)
        if resource is None:
            draft.warnings.append(f"Unrecognised name '{head}' in updates")
            return True
        fields = {k.lower(): v.strip() for k, v in _FIELD.findall(line)}
        blocker = fields.get("blocker")
        if blocker is not None and _NO_BLOCKER.match(blocker):
            blocker = None
        text = " ".join(f"{k}: {v}" for k, v in fields.items() if k != "blocker" and v)
        draft.add_statement(". ".join(v for v in (text, blocker) if v), resource)
        status = self._status_from_text(text)
        draft.set_attendance(head, status)
        if status is AttendanceStatus.PRESENT:
            draft.add_update(resource, text or line, blocker)
        draft.structured_hits += 1
        return True

    def _action_line(self, draft: _Draft, line: str, meeting_date: date | None) -> None:
        closed = bool(_DONE_MARK.match(line))
        body = _DONE_MARK.sub("", line).strip().lstrip("-*\u2022 ").strip()
        if not body:
            return
        fields = {k.lower(): v.strip() for k, v in _FIELD.findall(body)}
        text = body.split("|", 1)[0].strip()
        owner_raw = fields.get("owner")
        status = fields.get("status", "")
        if status and status.lower() in {"done", "closed", "completed", "resolved"}:
            closed = True
        self._add_action(draft, text, owner_raw, parse_text_date(fields.get("due", "") or ""), closed, meeting_date)

    def _add_action(
        self,
        draft: _Draft,
        text: str,
        owner_raw: str | None,
        due: date | None,
        closed: bool,
        meeting_date: date | None,
    ) -> None:
        resource = draft.project.resolve_person(owner_raw) if owner_raw else None
        if owner_raw and resource is None:
            draft.warnings.append(f"Action owner '{owner_raw}' not in roster")
        draft.actions.append(
            ActionItem(
                text=text[:300],
                raised_on=meeting_date or date.min,
                owner=resource.display_name if resource else owner_raw,
                owner_key=resource.key if resource else None,
                due=due,
                is_closed=closed,
            )
        )

    @staticmethod
    def _status_from_text(text: str) -> AttendanceStatus:
        if _LEAVE.search(text):
            return AttendanceStatus.ON_LEAVE
        if _ABSENT.search(text):
            return AttendanceStatus.ABSENT
        return AttendanceStatus.PRESENT

    @staticmethod
    def _blocker_from_text(text: str) -> str | None:
        match = _BLOCKER.search(text)
        if not match:
            return None
        return text[match.start():].strip().rstrip(".")

    @staticmethod
    def _summary_line(draft: _Draft, kind: str, value: str) -> None:
        """Summary block lines: 'Missed - Srini, Ganesh', 'PTO (planned/unplanned) - Srini (Second Half)'."""
        if _NO_BLOCKER.match(value) or not value.strip():
            return
        for resource in roster_mentions(draft.project, value):
            if kind == "missed":
                status = AttendanceStatus.MISSED_STANDUP
            elif kind.startswith("permission"):
                status = AttendanceStatus.PARTIAL_LEAVE
            elif kind.startswith(("pto", "leave", "on leave")) or _LEAVE.search(value):
                status = AttendanceStatus.ON_LEAVE
            else:
                status = AttendanceStatus.ABSENT
            if status is AttendanceStatus.ON_LEAVE and _HALF_DAY.search(value):
                status = AttendanceStatus.PARTIAL_LEAVE
            draft.set_attendance(resource.display_name, status, f"{kind}: {value.strip()}"[:200])
            draft.line_hits += 1

    @staticmethod
    def _impediment_line(draft: _Draft, value: str) -> None:
        if not value or _NO_BLOCKER.match(value):
            return
        for part in re.split(r";\s*", value):
            owner, _, text = part.partition(":")
            resource = draft.project.resolve_person(owner) if text else None
            draft.add_statement(text if resource else part, resource)
            if resource is not None:
                existing = draft.updates.get(resource.key)
                draft.updates[resource.key] = StandupUpdate(
                    person=resource.display_name,
                    resource_key=resource.key,
                    text=existing.text if existing else text.strip()[:500],
                    blocker=text.strip()[:300],
                    item_refs=tuple(dict.fromkeys((*(existing.item_refs if existing else ()), *_refs(text)))),
                )
            elif part.strip():
                draft.updates.setdefault(
                    "?team", StandupUpdate("Team", None, part[:300], part.strip()[:300], _refs(part))
                )

    def _free_line(self, draft: _Draft, line: str, meeting_date: date | None) -> None:
        conducted = _CONDUCTED.search(line)
        if conducted:
            draft.conducted = conducted.group(1).lower() == "yes"
            return
        summary = _SUMMARY.match(line)
        if summary:
            self._summary_line(draft, summary.group("kind").lower(), summary.group("value"))
            return
        impediment = _IMPEDIMENT.match(line)
        if impediment:
            self._impediment_line(draft, impediment.group("value").strip())
            return
        person_line = _PERSON_LINE.match(line)
        if person_line and len(person_line.group("name").split()) <= _MAX_NAME_WORDS:
            resource = draft.project.resolve_person(person_line.group("name"))
            if resource is not None:
                self._person_text(draft, resource, person_line.group("text"))
                draft.line_hits += 1
                return
            name = person_line.group("name").strip()
            if _LIST_PREFIX.match(line):
                if draft.last_person is not None:
                    # "Name" on its own line followed by bulleted tasks ("- GGO-15397 - ...").
                    self._continue_person(draft, draft.last_person, _LIST_PREFIX.sub("", line, count=1))
                    return
                # Summary/list rows like "Mode - Teams" or an unknown person's update.
                if _looks_like_name(name):
                    draft.warnings.append(f"Unrecognised name '{name}' - add to the project roster")
                return
        if _META_LINE.match(line):
            return
        standalone = self._standalone_name(draft, line)
        if standalone is not None:
            draft.last_person = standalone
            draft.set_attendance(standalone.display_name, AttendanceStatus.PRESENT, "gave an update")
            draft.line_hits += 1
            return
        if _HEADING.fullmatch(line) and not roster_mentions(draft.project, line):
            draft.last_person = None
            return
        if _LIST_PREFIX.match(line) and draft.last_person is not None:
            self._continue_person(draft, draft.last_person, _LIST_PREFIX.sub("", line, count=1))
            return
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            self._sentence(draft, sentence.strip().rstrip("."), meeting_date)

    @staticmethod
    def _standalone_name(draft: _Draft, line: str) -> Resource | None:
        """A line that is only a team member's name (layout: name, then bulleted tasks)."""
        text = line.strip().rstrip(":").strip()
        if not _STANDALONE_NAME.fullmatch(text):
            return None
        words = text.split()
        resource = draft.project.resolve_person(text)
        if resource is None:
            return None
        if len(words) == 1 or normalize_name(text) in resource.names():
            return resource
        return None

    def _continue_person(self, draft: _Draft, resource: Resource, text: str) -> None:
        text = text.strip()
        if not text:
            return
        draft.add_statement(text, resource)
        if resource.key not in draft.attendance:
            draft.set_attendance(resource.display_name, AttendanceStatus.PRESENT, text[:120])
        existing = draft.updates.get(resource.key)
        combined = f"{existing.text} {text}".strip() if existing else text
        draft.updates[resource.key] = StandupUpdate(
            person=resource.display_name,
            resource_key=resource.key,
            text=combined[:500],
            blocker=(existing.blocker if existing else None) or self._blocker_from_text(text),
            item_refs=tuple(dict.fromkeys((*(existing.item_refs if existing else ()), *_refs(text)))),
        )

    def candidate_names(self, text: str) -> list[str]:
        """Names that look like people giving updates (used to grow the roster from MOMs)."""
        document = decode_mom(text)
        names: list[str] = []
        in_tasks = False
        for line in document.text.splitlines():
            stripped = line.strip()
            if _TASK_SECTION.search(stripped):
                in_tasks = True
                continue
            if not in_tasks or not stripped:
                continue
            match = _PERSON_LINE.match(stripped)
            if match and _LIST_PREFIX.match(stripped) and _looks_like_name(match.group("name").strip()):
                names.append(match.group("name").strip())
            elif _STANDALONE_NAME.fullmatch(stripped.rstrip(":")) and _looks_like_name(stripped.rstrip(":")):
                names.append(stripped.rstrip(":").strip())
        return list(dict.fromkeys(names))

    def _person_text(self, draft: _Draft, resource: Resource, text: str) -> None:
        status = self._status_from_text(text)
        draft.set_attendance(resource.display_name, status, text.strip()[:120])
        draft.add_statement(text, resource)
        draft.last_person = resource
        if status is AttendanceStatus.PRESENT:
            draft.add_update(resource, text, self._blocker_from_text(text))

    def _sentence(self, draft: _Draft, sentence: str, meeting_date: date | None) -> None:
        if not sentence:
            return
        pending = _PENDING_FROM.match(sentence)
        if pending:
            what = pending.group("what").strip()
            draft.add_statement(sentence, None)
            self._add_action(
                draft, f"{what} pending", pending.group("who").strip(), None, False, meeting_date
            )
            draft.sentence_hits += 1
            return
        words = sentence.split()
        for size in (2, 1):
            if len(words) <= size:
                continue
            candidate = " ".join(words[:size])
            if not candidate[:1].isupper():
                continue
            if size == 2:
                key = normalize_name(candidate)
                exact = [r for r in draft.project.resources if key in r.names()]
                resource = exact[0] if len(exact) == 1 else None
            else:
                resource = draft.project.resolve_person(candidate)
            if resource is not None:
                self._person_text(draft, resource, " ".join(words[size:]))
                draft.sentence_hits += 1
                return
        # Continuation of the previous person's update, or a general team statement.
        draft.add_statement(sentence, draft.last_person)
