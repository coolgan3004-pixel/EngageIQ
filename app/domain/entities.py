from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date

from app.domain.enums import (
    AttendanceStatus,
    RiskCategory,
    RiskSeverity,
    SourceKind,
    WorkItemType,
    WorkState,
)
from app.domain.value_objects import WorkingCalendar

_NON_ALPHA = re.compile(r"[^a-z ]+")
_SPACES = re.compile(r"\s+")


def normalize_name(value: str) -> str:
    lowered = _NON_ALPHA.sub(" ", value.lower())
    return _SPACES.sub(" ", lowered).strip()


def is_client_role(role: str | None) -> bool:
    return bool(role) and "client" in (role or "").lower()


@dataclass(frozen=True)
class Resource:
    """A person with one global identity; project assignment is held by the project."""

    key: str
    display_name: str
    email: str | None = None
    aliases: tuple[str, ...] = ()
    role: str | None = None
    allocation_pct: int = 100
    expected_in_standup: bool = True
    critical: bool = False

    @property
    def is_client(self) -> bool:
        """Client-side people (role contains "client") are excluded from sprint and presence metrics."""
        return is_client_role(self.role)

    def names(self) -> tuple[str, ...]:
        candidates = [self.display_name, self.key, *self.aliases]
        if self.email:
            candidates.append(self.email.split("@", 1)[0].replace(".", " "))
        normalized = {normalize_name(c) for c in candidates if c}
        return tuple(sorted(n for n in normalized if n))


ROLE_TITLES: Mapping[str, str] = {
    "project_lead": "Project Lead",
    "tech_lead": "Tech Lead",
    "delivery_manager": "Delivery Manager",
    "scrum_master": "Scrum Master",
    "qa_lead": "QA Lead",
    "client_po": "Client PO",
}


@dataclass(frozen=True)
class Project:
    code: str
    name: str
    account: str
    calendar: WorkingCalendar
    timezone: str = "UTC"
    business_priority: int = 2
    contacts: Mapping[str, str] = field(default_factory=dict)
    resources: tuple[Resource, ...] = ()
    capacity_points: float | None = None
    capacity_points_per_person: float | None = None
    folder: str | None = None

    @property
    def delivery_manager(self) -> str | None:
        return self.contacts.get("delivery_manager") or self.contacts.get("project_lead")

    @property
    def standup_team(self) -> tuple[Resource, ...]:
        return tuple(r for r in self.resources if r.expected_in_standup and not r.is_client)

    def resource(self, key: str) -> Resource | None:
        return next((r for r in self.resources if r.key == key), None)

    def resolve_person(self, raw_name: str) -> Resource | None:
        """Map a free-text name to a configured resource. Returns None when unknown or ambiguous."""
        name = normalize_name(raw_name)
        if not name:
            return None
        exact = [r for r in self.resources if name in r.names()]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            return None
        first = name.split(" ", 1)[0]
        token_matches = [
            r for r in self.resources if any(n.split(" ", 1)[0] == first for n in r.names())
        ]
        if len(token_matches) == 1:
            return token_matches[0]
        if token_matches:
            return None
        # Short forms such as "Srini" (Srinivasu), "Kalai" (Kalaivani), "Hari" (Hariharan).
        if len(first) >= 4:
            prefix_matches = [
                r for r in self.resources
                if any(n.split(" ", 1)[0].startswith(first) for n in r.names())
            ]
            if len(prefix_matches) == 1:
                return prefix_matches[0]
        return None

    def contact_label(self, role: str) -> str:
        title = ROLE_TITLES.get(role, role.replace("_", " ").title())
        person = self.contacts.get(role)
        return f"{title} - {person}" if person else title


@dataclass(frozen=True)
class SprintQuality:
    """Delivery-quality counters recorded for a sprint (workbook remarks + QA capture)."""

    peer_crc: int | None = None
    onsite_crc: int | None = None
    client_crc: int | None = None
    bouncebacks: int | None = None
    internal_defects: int | None = None
    external_defects: int | None = None
    carry_forward: int | None = None
    qa_defects_raised: int | None = None
    qa_defects_rejected: int | None = None
    qa_valid_defects: int | None = None
    qa_p1: int | None = None
    qa_p2: int | None = None
    test_cases_executed: int | None = None

    @property
    def total_crc(self) -> int | None:
        parts = [v for v in (self.peer_crc, self.onsite_crc, self.client_crc) if v is not None]
        return sum(parts) if parts else None

    @property
    def total_defects(self) -> int | None:
        parts = [v for v in (self.internal_defects, self.external_defects) if v is not None]
        if parts:
            return sum(parts)
        return self.qa_valid_defects

    @property
    def has_data(self) -> bool:
        return any(v is not None for v in self.__dict__.values())


@dataclass(frozen=True)
class Sprint:
    key: str
    name: str
    start: date | None
    end: date | None
    committed_points: float | None = None
    completed_points: float | None = None
    scope_change_points: float | None = None
    scope_change_note: str | None = None
    remarks: str | None = None
    audit_status: str | None = None
    source: SourceKind = SourceKind.SPRINT_METRICS
    reference: str | None = None
    quality: SprintQuality | None = None
    unplanned_leave_days: Mapping[str, float] = field(default_factory=dict)
    planned_leave_days: float | None = None

    def contains(self, day: date) -> bool:
        return self.start is not None and self.end is not None and self.start <= day <= self.end


@dataclass(frozen=True)
class WorkItem:
    item_id: str
    title: str
    item_type: WorkItemType
    status: str
    state: WorkState
    sprint_key: str
    points: float | None = None
    assignees: tuple[str, ...] = ()
    is_stretch: bool = False
    is_blocked: bool = False
    blocked_reason: str | None = None
    blocked_since: date | None = None
    status_since: date | None = None
    added_after_start: bool | None = None
    priority: str | None = None
    is_external: bool | None = None
    source: SourceKind = SourceKind.SPRINT_METRICS
    reference: str | None = None
    crc_comments: int = 0
    pr_created: date | None = None
    pr_approved: date | None = None

    @property
    def is_open(self) -> bool:
        return self.state is not WorkState.DONE

    @property
    def review_days(self) -> int | None:
        if self.pr_created is None or self.pr_approved is None or self.pr_approved < self.pr_created:
            return None
        return (self.pr_approved - self.pr_created).days


@dataclass(frozen=True)
class SprintMembership:
    """An item's membership in a sprint and its state when that sprint was last observed."""

    item_id: str
    sprint_key: str
    sprint_name: str
    sprint_end: date | None
    state: WorkState
    is_stretch: bool = False


@dataclass(frozen=True)
class AttendanceEntry:
    person: str
    resource_key: str | None
    status: AttendanceStatus
    note: str | None = None


@dataclass(frozen=True)
class StandupUpdate:
    person: str
    resource_key: str | None
    text: str
    blocker: str | None = None
    item_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class ActionItem:
    text: str
    raised_on: date
    owner: str | None = None
    owner_key: str | None = None
    due: date | None = None
    is_closed: bool = False
    source_ref: str | None = None

    @property
    def fingerprint(self) -> str:
        return normalize_name(f"{self.owner_key or self.owner or ''} {self.text}")[:200]


@dataclass(frozen=True)
class MeetingRisk:
    """A risk sentence found in the minutes. ``quote`` is the verbatim source sentence."""

    category: RiskCategory
    summary: str
    severity: RiskSeverity
    quote: str
    owner: str | None = None
    owner_key: str | None = None
    item_refs: tuple[str, ...] = ()

    @property
    def anchor(self) -> str:
        """Stable identity across days: the same item/person/category maps to one problem."""
        if self.item_refs:
            return f"{self.category.value}:item:{self.item_refs[0]}"
        if self.owner_key:
            return f"{self.category.value}:person:{self.owner_key}"
        return f"{self.category.value}:general"


@dataclass(frozen=True)
class MeetingStatement:
    """One sentence from the minutes, attributed to a person when the MOM makes that clear."""

    text: str
    person: str | None = None
    resource_key: str | None = None
    item_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class StandupMeeting:
    meeting_date: date
    source_ref: str
    conducted: bool | None = None
    attendance: tuple[AttendanceEntry, ...] = ()
    updates: tuple[StandupUpdate, ...] = ()
    action_items: tuple[ActionItem, ...] = ()
    decisions: tuple[str, ...] = ()
    statements: tuple[MeetingStatement, ...] = ()
    confidence: float = 1.0
    warnings: tuple[str, ...] = ()
    extractor: str = "rules"

    def attendance_of(self, resource_key: str) -> AttendanceStatus:
        for entry in self.attendance:
            if entry.resource_key == resource_key:
                return entry.status
        return AttendanceStatus.NOT_MENTIONED

    def update_of(self, resource_key: str) -> StandupUpdate | None:
        return next((u for u in self.updates if u.resource_key == resource_key), None)
