"""Read-only parser for the per-project sprint metrics workbook (+ optional QA capture workbook).

Layout (GP template, e.g. "MCS - Sprint Metrics.xlsx"):
* ``Dashboard``          - row 1: Current Sprint / Users; row 2+: one row per sprint with
                           Assigned, Completed, scope change, Remarks ("Peer CRC: 0 | Onsite CRC: 2
                           | Client CRC: 3 | Bouncebacks: 0 | Internal Defects: 0 | ..."),
                           Unplanned Leaves ("Florina - 1 | Ganesh - 1"), Planned Leave, audit.
* ``<Sprint>-Status``    - one row per story: developer, status, points, CRC comment columns,
                           PR created / approved dates.
* ``<Sprint>-Defects``   - one row per defect.
* ``Sprint QA Capture``  - (here or in "<X>_QA_Sprint_Metrics_Capture.xlsx") defects raised,
                           rejected/bounced, valid, P1..P4 per sprint.
Columns are located by header text, so column order and wording changes do not break parsing.
"""

from __future__ import annotations

import io
import re
import warnings
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any

import openpyxl
from openpyxl.worksheet._read_only import ReadOnlyWorksheet

from app.application.dto import MetricsWorkbookConfig, SprintMetricsData, StatusMapping
from app.domain.entities import Project, Sprint, SprintMembership, SprintQuality, WorkItem
from app.domain.enums import SourceKind, WorkItemType, WorkState

_SPACES = re.compile(r"\s+")
_SP_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s*sp\b", re.IGNORECASE)
_LEADING_SUM = re.compile(r"^\s*(\d+(?:\.\d+)?(?:\s*\+\s*\d+(?:\.\d+)?)*)")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_PERSON_SPLIT = re.compile(r"\s*(?:/|,|&|\band\b)\s*", re.IGNORECASE)
_DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%m/%d/%Y", "%d-%b-%Y", "%d %b %Y")
_MAX_EMPTY_ROWS = 50
_PLACEHOLDERS = frozenset({"na", "n/a", "nil", "none", "tbd", "-", "--", "unassigned", "no", "0"})
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_LEAVE_ENTRY = re.compile(r"([A-Za-z][A-Za-z .']{0,40}?)\s*[-:\u2013]\s*(\d+(?:\.\d+)?)?\s*$")

# Remarks counters: "Peer CRC: 0 | Onsite CRC: 2 | Client CRC: 3 | Bouncebacks: 0 | ..."
REMARK_COUNTERS: Mapping[str, tuple[str, ...]] = {
    "peer_crc": ("peer crc", "internal crc"),
    "onsite_crc": ("onsite crc",),
    "client_crc": ("client crc", "external crc"),
    "bouncebacks": ("bouncebacks", "bounceback", "bounce backs", "bounce back"),
    "internal_defects": ("internal defects", "internal defect", "qa defects"),
    "external_defects": ("external defects", "external defect", "escaped defects"),
    "carry_forward": ("development ticket carry forwarded", "carry forwarded", "carry forward"),
}
_COUNTER_RE = re.compile(
    r"(?P<label>[A-Za-z][A-Za-z ]{2,45}?)\s*[:\-\u2013]\s*(?P<value>\d+)", re.IGNORECASE
)

DASHBOARD_COLUMNS = {
    "sprint": ("sprint #", "sprint", "sprint name"),
    "start": ("sprint start date", "start date"),
    "end": ("sprint end date", "end date"),
    "assigned": ("assigned", "committed", "assigned points"),
    "completed": ("completed", "completed points"),
    "scope": ("story points introduced/removed", "scope change"),
    "remarks": ("remarks",),
    "audit": ("data sanity audit status", "audit status"),
    "unplanned": ("unplanned leaves", "unplanned leave"),
    "planned": ("planned leave", "planned leaves"),
}
STATUS_COLUMNS = {
    "id": ("story id/defect id", "story / defect #", "story/defect #", "story id", "id", "story/defect id"),
    "sprint": ("sprint", "sprint #"),
    "start": ("sprint start date",),
    "end": ("sprint end date",),
    "developer": ("developer", "developer / qa", "developer/qa", "assignee", "owner"),
    "title": ("description", "summary", "title"),
    "status": ("status",),
    "points": ("estimated(hrs/sp)", "estimated(sp)", "estimated (sp)", "story points", "sp", "estimated",
               "points", "estimated*"),
    "comments": ("comments",),
    "crc_peer": ("internal peer code review comments, if any", "peer code review comments, if any"),
    "crc_onsite": ("code review comments, if any",),
    "crc_client": ("code review comments, if any2",),
    "pr_created": ("pr created date",),
    "pr_approved": ("pr approved date",),
    "client_approved": ("approved date",),
}
DEFECT_COLUMNS = {
    "id": ("story/defect id", "story / defect #", "story/defect #", "defect id", "id"),
    "sprint": ("sprint #", "sprint"),
    "developer": ("developer", "developer / qa", "developer/qa", "assignee"),
    "issue_type": ("issue type",),
    "title": ("issue description", "description", "summary"),
    "priority": ("priority",),
    "type": ("type",),
    "status": ("status",),
}
# QA capture columns are matched by prefix (headers are long and sometimes truncated).
QA_PREFIXES = {
    "sprint_id": "sprint id",
    "start": "sprint start",
    "end": "sprint end",
    "raised": "defects raised",
    "rejected": "defects rejected",
    "valid": "valid defects",
    "p1": "p1",
    "p2": "p2",
    "executed": "test cases executed",
}


def sprint_key(name: str) -> str:
    cleaned = re.sub(r"[-\s]+(status|defects)\s*$", "", name.strip(), flags=re.IGNORECASE)
    cleaned = cleaned.lower().replace("stretch", " ").replace("-", " ")
    return _SPACES.sub(" ", cleaned).strip()


def sprint_display_name(name: str) -> str:
    cleaned = re.sub(r"[-\s]+(status|defects)\s*$", "", name.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\bstretch\b", " ", cleaned, flags=re.IGNORECASE).replace(" - ", " ")
    return _SPACES.sub(" ", cleaned).strip()


def _norm_header(value: Any) -> str:
    return _SPACES.sub(" ", str(value or "")).strip().lower()


_EXCEL_ERRORS = frozenset(
    {"#N/A", "#NAME?", "#REF!", "#VALUE!", "#DIV/0!", "#NUM!", "#NULL!", "#SPILL!", "#CALC!",
     "#GETTING_DATA"}
)


def clean(value: Any) -> Any:
    """Drop Excel error values (#N/A, #NAME?...) and blank strings."""
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped or stripped.upper() in _EXCEL_ERRORS:
            return None
        return stripped
    return value


def to_date(value: Any) -> date | None:
    value = clean(value)
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(value[:11].strip(), fmt).date()
            except ValueError:
                continue
    return None


def to_points(value: Any) -> float | None:
    """Parse point cells such as ``25 (9 +16)``, ``1+8+8``, ``Nil``, ``moved ... (6SP)``."""
    value = clean(value)
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value)
    if text.strip().lower() in {"nil", "none", "na", "n/a", "-"}:
        return 0.0
    sp = _SP_PATTERN.search(text)
    if sp:
        return float(sp.group(1))
    lead = _LEADING_SUM.match(text)
    if lead:
        return float(sum(float(n) for n in _NUMBER.findall(lead.group(1))))
    return None


def to_int(value: Any) -> int | None:
    value = clean(value)
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    match = _NUMBER.search(str(value))
    return int(float(match.group(0))) if match else None


def to_id(value: Any) -> str | None:
    value = clean(value)
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = re.sub(r"\s*-\s*", "-", str(value).strip().lstrip("#"))
    return text.upper() if re.fullmatch(r"[A-Za-z]+-\d+", text) else text


def _strip_suffix(sheet_name: str, suffixes: Sequence[str]) -> str | None:
    """'MCS 26 Sprint 21-Status' / '2.6 MO Sprint 9-status' -> sprint name (case-insensitive)."""
    stripped = sheet_name.strip()
    for suffix in suffixes:
        if stripped.lower().endswith(suffix.lower()):
            return stripped[: -len(suffix)]
    return None


def has_comment(value: Any) -> bool:
    value = clean(value)
    if value is None:
        return False
    return str(value).strip().lower().rstrip(".") not in _PLACEHOLDERS


def parse_remark_counters(text: str | None) -> dict[str, int]:
    """Extract counters like 'Onsite CRC: 2' from the Dashboard Remarks cell."""
    if not text:
        return {}
    found: dict[str, int] = {}
    for match in _COUNTER_RE.finditer(text.replace("\n", " | ")):
        label = _SPACES.sub(" ", match.group("label")).strip().lower()
        for key, names in REMARK_COUNTERS.items():
            if key not in found and any(label.endswith(n) for n in names):
                found[key] = int(match.group("value"))
                break
    return found


def parse_leave_entries(text: str | None) -> dict[str, float]:
    """'Hari -  | Srini- | Florina - 1 | Ganesh - 0.5' -> {'Florina': 1.0, 'Ganesh': 0.5}."""
    if not text:
        return {}
    result: dict[str, float] = {}
    for part in re.split(r"[|\n;,]", text):
        match = _LEAVE_ENTRY.match(part.strip())
        if match and match.group(2):
            days = float(match.group(2))
            if days > 0:
                result[match.group(1).strip()] = days
    return result


@dataclass
class _SprintAcc:
    key: str
    name: str
    start: date | None = None
    end: date | None = None
    committed: float | None = None
    completed: float | None = None
    scope: float | None = None
    scope_note: str | None = None
    remarks: str | None = None
    audit: str | None = None
    reference: str | None = None
    counters: dict[str, int] = field(default_factory=dict)
    qa: dict[str, int] = field(default_factory=dict)
    unplanned: dict[str, float] = field(default_factory=dict)
    planned: float | None = None
    items: dict[str, WorkItem] = field(default_factory=dict)


@dataclass
class _ReadState:
    sprints: dict[str, _SprintAcc] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    names: dict[str, None] = field(default_factory=dict)
    current_sprint: str | None = None


class ExcelSprintMetricsReader:
    """Implements ISprintMetricsReader. Opens workbooks read-only from bytes; never writes."""

    def read(
        self,
        content: bytes,
        *,
        config: MetricsWorkbookConfig,
        mapping: StatusMapping,
        project: Project,
        reference: str,
        qa_content: bytes | None = None,
    ) -> SprintMetricsData:
        state = _ReadState()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            self._read_main(content, config, mapping, project, reference, state)
            if qa_content is not None:
                self._read_qa_workbook(qa_content, state)
        return self._build(state)

    # ------------------------------------------------------------------ workbook passes
    def _read_main(
        self,
        content: bytes,
        config: MetricsWorkbookConfig,
        mapping: StatusMapping,
        project: Project,
        reference: str,
        state: _ReadState,
    ) -> None:
        workbook = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        try:
            if config.dashboard_sheet in workbook.sheetnames:
                self._read_dashboard(workbook[config.dashboard_sheet], reference, state)
            else:
                state.issues.append(f"Sheet '{config.dashboard_sheet}' not found")
            for name in workbook.sheetnames:
                base = _strip_suffix(name, (config.status_sheet_suffix,))
                if base is not None:
                    self._read_status_sheet(
                        workbook[name], base, mapping, project, f"{reference}::{name}", state
                    )
            for name in workbook.sheetnames:
                base = _strip_suffix(name, (config.defects_sheet_suffix, "-defect"))
                if base is not None:
                    self._read_defect_sheet(
                        workbook[name], base, mapping, project, f"{reference}::{name}", state
                    )
            for name in workbook.sheetnames:
                if name.strip().lower() == "sprint qa capture":
                    self._read_qa_sheet(workbook[name], state)
        finally:
            workbook.close()

    def _read_qa_workbook(self, content: bytes, state: _ReadState) -> None:
        try:
            workbook = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        except Exception as exc:  # optional source - never fail the main read
            state.issues.append(f"QA capture workbook unreadable: {exc}")
            return
        try:
            for name in workbook.sheetnames:
                if name.strip().lower() == "sprint qa capture":
                    self._read_qa_sheet(workbook[name], state)
        finally:
            workbook.close()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _rows(sheet: Any) -> Iterator[tuple[Any, ...]]:
        empty = 0
        for row in sheet.iter_rows(values_only=True):
            if all(clean(v) is None for v in row):
                empty += 1
                if empty >= _MAX_EMPTY_ROWS:
                    return
                continue
            empty = 0
            yield row

    @staticmethod
    def _locate(header: Sequence[Any], spec: Mapping[str, tuple[str, ...]]) -> dict[str, int]:
        """Exact header names first; a trailing '*' in the spec means 'starts with'."""
        normalized = [_norm_header(h) for h in header]
        found: dict[str, int] = {}
        for field_name, names in spec.items():
            for candidate in names:
                if candidate.endswith("*"):
                    prefix = candidate[:-1]
                    index = next((i for i, h in enumerate(normalized) if h.startswith(prefix)), None)
                    if index is not None:
                        found[field_name] = index
                        break
                elif candidate in normalized:
                    found[field_name] = normalized.index(candidate)
                    break
        return found

    @staticmethod
    def _get(row: Sequence[Any], cols: Mapping[str, int], name: str) -> Any:
        idx = cols.get(name)
        if idx is None or idx >= len(row):
            return None
        return clean(row[idx])

    @staticmethod
    def _sprint(state: _ReadState, base_name: str) -> _SprintAcc:
        key = sprint_key(base_name)
        return state.sprints.setdefault(key, _SprintAcc(key, sprint_display_name(base_name)))

    # ------------------------------------------------------------------ dashboard
    def _read_dashboard(self, sheet: ReadOnlyWorksheet, ref: str, state: _ReadState) -> None:
        cols: dict[str, int] | None = None
        for row in self._rows(sheet):
            if cols is None:
                self._read_dashboard_meta(row, state)
                located = self._locate(row, DASHBOARD_COLUMNS)
                if {"sprint", "assigned"} <= located.keys():
                    cols = located
                continue
            raw_name = self._get(row, cols, "sprint")
            if not isinstance(raw_name, str) or "sprint" not in raw_name.lower():
                continue
            acc = self._sprint(state, raw_name)
            acc.start = to_date(self._get(row, cols, "start")) or acc.start
            acc.end = to_date(self._get(row, cols, "end")) or acc.end
            acc.committed = to_points(self._get(row, cols, "assigned"))
            acc.completed = to_points(self._get(row, cols, "completed"))
            scope_raw = self._get(row, cols, "scope")
            acc.scope = to_points(scope_raw)
            acc.scope_note = str(scope_raw)[:200] if scope_raw is not None else None
            remarks = self._get(row, cols, "remarks")
            acc.remarks = str(remarks)[:1000] if remarks is not None else None
            acc.counters = parse_remark_counters(acc.remarks)
            audit = self._get(row, cols, "audit")
            acc.audit = str(audit) if audit is not None else None
            unplanned = self._get(row, cols, "unplanned")
            acc.unplanned = parse_leave_entries(str(unplanned)) if unplanned is not None else {}
            for name in acc.unplanned:
                state.names.setdefault(name, None)
            acc.planned = to_points(self._get(row, cols, "planned"))
            acc.reference = f"{ref}::{sheet.title}"
        if cols is None:
            state.issues.append("Dashboard header row (Sprint #, Assigned) not found")

    @staticmethod
    def _read_dashboard_meta(row: Sequence[Any], state: _ReadState) -> None:
        """Row 1: 'Current Sprint' | <name> | ... | 'Users' | <emails>."""
        labels = [_norm_header(v) for v in row]
        for index, label in enumerate(labels):
            if index + 1 >= len(row):
                break
            value = clean(row[index + 1])
            if value is None:
                continue
            if label == "users":
                state.emails.extend(e.lower() for e in _EMAIL.findall(str(value)))
            elif label == "current sprint" and isinstance(value, str):
                state.current_sprint = value

    # ------------------------------------------------------------------ status sheets
    def _assignees(self, raw: Any, project: Project, state: _ReadState) -> tuple[str, ...]:
        if raw is None:
            return ()
        result: list[str] = []
        for part in _PERSON_SPLIT.split(str(raw)):
            part = part.strip()
            if not part or part.lower() in _PLACEHOLDERS:
                continue
            state.names.setdefault(part, None)
            resource = project.resolve_person(part)
            result.append(resource.key if resource else part)
        return tuple(dict.fromkeys(result))

    def _read_status_sheet(
        self,
        sheet: ReadOnlyWorksheet,
        base_name: str,
        mapping: StatusMapping,
        project: Project,
        ref: str,
        state: _ReadState,
    ) -> None:
        acc = self._sprint(state, base_name)
        acc.reference = acc.reference or ref
        rows = self._rows(sheet)
        header = next(rows, None)
        if header is None:
            return
        cols = self._locate(header, STATUS_COLUMNS)
        if "id" not in cols or "status" not in cols:
            state.issues.append(f"{sheet.title}: ID/Status columns not found")
            return
        starts: list[date] = []
        ends: list[date] = []
        for row in rows:
            item_id = to_id(self._get(row, cols, "id"))
            if not item_id:
                continue
            status = str(self._get(row, cols, "status") or "")
            state_value = mapping.state_of(status)
            if status and state_value is WorkState.UNKNOWN:
                state.issues.append(f"{sheet.title}: unmapped status '{status}'")
            row_sprint = str(self._get(row, cols, "sprint") or "")
            start, end = to_date(self._get(row, cols, "start")), to_date(self._get(row, cols, "end"))
            if start:
                starts.append(start)
            if end:
                ends.append(end)
            crc = sum(1 for c in ("crc_peer", "crc_onsite", "crc_client") if has_comment(self._get(row, cols, c)))
            lowered = status.lower()
            acc.items[item_id] = WorkItem(
                item_id=item_id,
                title=str(self._get(row, cols, "title") or "")[:300],
                item_type=WorkItemType.DEFECT if lowered.startswith("defect") else WorkItemType.STORY,
                status=status or "unknown",
                state=state_value,
                sprint_key=acc.key,
                points=to_points(self._get(row, cols, "points")),
                assignees=self._assignees(self._get(row, cols, "developer"), project, state),
                is_stretch="stretch" in row_sprint.lower(),
                is_blocked="blocked" in lowered or "on hold" in lowered,
                blocked_reason=f"Status '{status}'" if "blocked" in lowered or "on hold" in lowered else None,
                source=SourceKind.SPRINT_METRICS,
                reference=ref,
                crc_comments=crc,
                pr_created=to_date(self._get(row, cols, "pr_created")),
                pr_approved=to_date(self._get(row, cols, "pr_approved"))
                or to_date(self._get(row, cols, "client_approved")),
            )
        if acc.start is None and starts:
            acc.start = max(set(starts), key=starts.count)
        if acc.end is None and ends:
            acc.end = max(set(ends), key=ends.count)

    def _read_defect_sheet(
        self,
        sheet: ReadOnlyWorksheet,
        base_name: str,
        mapping: StatusMapping,
        project: Project,
        ref: str,
        state: _ReadState,
    ) -> None:
        acc = self._sprint(state, base_name)
        rows = self._rows(sheet)
        header = next(rows, None)
        if header is None:
            return
        cols = self._locate(header, DEFECT_COLUMNS)
        if "id" not in cols or "status" not in cols:
            state.issues.append(f"{sheet.title}: ID/Status columns not found")
            return
        for row in rows:
            item_id = to_id(self._get(row, cols, "id"))
            if not item_id:
                continue
            status = str(self._get(row, cols, "status") or "")
            issue_type = str(self._get(row, cols, "issue_type") or "defect").lower()
            kind = str(self._get(row, cols, "type") or "").lower()
            defect = WorkItem(
                item_id=item_id,
                title=str(self._get(row, cols, "title") or "")[:300],
                item_type=WorkItemType.DEFECT if "defect" in issue_type or "bug" in issue_type else WorkItemType.STORY,
                status=status or "unknown",
                state=mapping.state_of(status),
                sprint_key=acc.key,
                assignees=self._assignees(self._get(row, cols, "developer"), project, state),
                is_stretch="stretch" in str(self._get(row, cols, "sprint") or "").lower(),
                priority=self._get(row, cols, "priority"),
                is_external=(kind == "external") if kind else None,
                source=SourceKind.SPRINT_METRICS,
                reference=ref,
            )
            existing = acc.items.get(item_id)
            if existing is not None:
                defect = replace(
                    existing,
                    item_type=WorkItemType.DEFECT,
                    priority=defect.priority,
                    is_external=defect.is_external,
                )
            acc.items[item_id] = defect

    # ------------------------------------------------------------------ QA capture
    def _read_qa_sheet(self, sheet: ReadOnlyWorksheet, state: _ReadState) -> None:
        cols: dict[str, int] | None = None
        by_start = {acc.start: acc for acc in state.sprints.values() if acc.start}
        by_end = {acc.end: acc for acc in state.sprints.values() if acc.end}
        for row in self._rows(sheet):
            if cols is None:
                normalized = [_norm_header(v) for v in row]
                if normalized and normalized[0] == "sprint id":
                    cols = {
                        key: next(i for i, h in enumerate(normalized) if h.startswith(prefix))
                        for key, prefix in QA_PREFIXES.items()
                        if any(h.startswith(prefix) for h in normalized)
                    }
                continue
            start, end = to_date(self._get(row, cols, "start")), to_date(self._get(row, cols, "end"))
            acc = (by_start.get(start) if start else None) or (by_end.get(end) if end else None)
            if acc is None:
                continue
            values = {
                "qa_defects_raised": to_int(self._get(row, cols, "raised")),
                "qa_defects_rejected": to_int(self._get(row, cols, "rejected")),
                "qa_valid_defects": to_int(self._get(row, cols, "valid")),
                "qa_p1": to_int(self._get(row, cols, "p1")),
                "qa_p2": to_int(self._get(row, cols, "p2")),
                "test_cases_executed": to_int(self._get(row, cols, "executed")),
            }
            acc.qa.update({k: v for k, v in values.items() if v is not None})

    # ------------------------------------------------------------------ result
    @staticmethod
    def _merge_by_dates(state: _ReadState) -> None:
        """Attach status-sheet stories to the Dashboard sprint with the same dates.

        Some teams name sheets differently from the Dashboard ("2.5 Kaleida Nutrition S8" vs
        "2.6 MO Sprint 9"); dates are the reliable join key.
        """
        dashboard = [a for a in state.sprints.values() if a.committed is not None or a.remarks or a.completed is not None]
        for acc in list(state.sprints.values()):
            if any(acc is d for d in dashboard) or not acc.items or acc.start is None:
                continue
            target = next((d for d in dashboard if d.start == acc.start and (d.end == acc.end or acc.end is None)
                           and d.key != acc.key), None)
            if target is None:
                continue
            for item_id, item in acc.items.items():
                target.items.setdefault(item_id, replace(item, sprint_key=target.key))
            target.qa = {**acc.qa, **target.qa}
            del state.sprints[acc.key]

    @classmethod
    def _build(cls, state: _ReadState) -> SprintMetricsData:
        cls._merge_by_dates(state)
        built: list[Sprint] = []
        items: list[WorkItem] = []
        memberships: list[SprintMembership] = []
        for acc in state.sprints.values():
            quality_values: dict[str, Any] = {**acc.counters, **acc.qa}
            quality = SprintQuality(**quality_values) if quality_values else None
            sprint = Sprint(
                key=acc.key,
                name=acc.name,
                start=acc.start,
                end=acc.end,
                committed_points=acc.committed,
                completed_points=acc.completed,
                scope_change_points=acc.scope,
                scope_change_note=acc.scope_note,
                remarks=acc.remarks,
                audit_status=acc.audit,
                source=SourceKind.SPRINT_METRICS,
                reference=acc.reference,
                quality=quality,
                unplanned_leave_days=dict(acc.unplanned),
                planned_leave_days=acc.planned,
            )
            built.append(sprint)
            for item in acc.items.values():
                items.append(item)
                memberships.append(
                    SprintMembership(
                        item_id=item.item_id,
                        sprint_key=acc.key,
                        sprint_name=acc.name,
                        sprint_end=acc.end,
                        state=item.state,
                        is_stretch=item.is_stretch,
                    )
                )
        built.sort(key=lambda s: (s.start is None, s.start or date.min, s.key))
        return SprintMetricsData(
            sprints=tuple(built),
            items=tuple(items),
            memberships=tuple(memberships),
            team_emails=tuple(dict.fromkeys(state.emails)),
            people_seen=tuple(state.names),
            current_sprint_name=state.current_sprint,
            warnings=tuple(dict.fromkeys(state.issues)),
        )
