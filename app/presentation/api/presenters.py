"""Turn domain/application objects into JSON-friendly dicts for the dashboard."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from typing import Any

from app.application.dto import ProjectSummary
from app.domain.entities import Sprint, StandupMeeting, WorkItem
from app.domain.enums import AttendanceStatus, HealthStatus, Priority, ProblemStatus, WorkState
from app.domain.problem import Problem, ProblemEvent
from app.domain.scorecard import TrackScore

TRACK_ORDER = ("commitment", "delivery", "resource")


def track_json(track: TrackScore) -> dict[str, Any]:
    return {
        "track": track.track.value,
        "status": track.status.value,
        "score": track.score,
        "headline": track.headline,
        "as_of": track.as_of,
        "reasons": list(track.reasons),
        "metrics": [
            {"key": m.key, "label": m.label, "value": m.value, "unit": m.unit, "status": m.status.value,
             "hint": m.hint}
            for m in track.metrics
        ],
    }


def card_json(summary: ProjectSummary, problems: Sequence[Problem]) -> dict[str, Any]:
    card = summary.scorecard
    sprint = summary.sprint
    open_problems = sorted(problems, key=lambda p: (p.priority, p.due_on))
    return {
        "code": summary.code,
        "name": summary.name,
        "folder": summary.folder,
        "account": summary.account,
        "delivery_manager": summary.delivery_manager,
        "as_of": summary.as_of,
        "synced_at": summary.synced_at,
        "health": summary.health.value,
        "health_score": summary.health_score,
        "reasons": list(summary.health_reasons),
        "team_size": card.team_size if card else None,
        "sprint": None if sprint is None else {
            "name": sprint.name, "start": sprint.start, "end": sprint.end, "day": sprint.day_number,
            "total_days": sprint.total_days, "remaining_days": sprint.remaining_days,
            "committed": sprint.committed_points, "done": sprint.done_points, "testing": sprint.testing_points,
            "done_pct": round(sprint.done_pct), "expected_pct": round(sprint.expected_pct),
            "open_items": sprint.open_items,
        },
        "tracks": {t.track.value: track_json(t) for t in card.tracks} if card else {},
        "counts": dict(summary.counts),
        "alerts": [
            {"id": p.id, "priority": p.priority.name, "track": p.track, "title": p.title, "status": p.status.value}
            for p in open_problems if p.priority <= Priority.P2
        ][:5],
        "sources": [
            {"kind": s.kind.value, "state": s.state.value, "message": s.message, "detail": s.detail}
            for s in summary.sources
        ],
    }


def problem_json(problem: Problem, today: date) -> dict[str, Any]:
    return {
        "id": problem.id,
        "project": problem.project_code,
        "rule_id": problem.rule_id,
        "track": problem.track,
        "priority": problem.priority.name,
        "category": problem.category,
        "title": problem.title,
        "detail": problem.detail,
        "contact": problem.contact,
        "recommended_action": problem.recommended_action,
        "questions": list(problem.questions),
        "due_on": problem.due_on,
        "overdue": problem.due_on < today and problem.status is ProblemStatus.OPEN,
        "status": problem.status.value,
        "worsened": problem.worsened,
        "first_detected_on": problem.first_detected_on,
        "days_open": (today - problem.first_detected_on).days,
        "follow_up_on": problem.follow_up_on,
        "last_note": problem.last_note,
        "evidence": [
            {"source": e.source.value, "summary": e.summary, "reference": e.reference, "observed_on": e.observed_on}
            for e in problem.evidence
        ],
    }


def event_json(event: ProblemEvent) -> dict[str, Any]:
    return {"on": event.on, "event": event.event_type, "from": event.from_status, "to": event.to_status,
            "note": event.note, "actor": event.actor}


def action_center(
    summaries: Sequence[ProjectSummary], attention: Sequence[Problem], follow_ups: Sequence[Problem], today: date
) -> dict[str, Any]:
    """'What should I focus on today?' - critical projects first, then concerns per track."""
    by_project: dict[str, list[Problem]] = defaultdict(list)
    for problem in attention:
        by_project[problem.project_code].append(problem)
    names = {s.code: s.name for s in summaries}
    critical: list[dict[str, Any]] = []
    for summary in sorted(summaries, key=lambda s: (s.health_score if s.health_score is not None else 101)):
        p1 = [p for p in by_project.get(summary.code, []) if p.priority is Priority.P1]
        if summary.health is HealthStatus.CRITICAL or p1:
            critical.append({
                "code": summary.code, "name": summary.name, "health": summary.health.value,
                "health_score": summary.health_score,
                "points": [p.title for p in sorted(by_project.get(summary.code, []), key=lambda p: p.priority)][:4]
                or list(summary.health_reasons[:3]),
            })
    concerns: dict[str, list[dict[str, Any]]] = {t: [] for t in TRACK_ORDER}
    for problem in sorted(attention, key=lambda p: (p.priority, p.due_on, -p.severity)):
        item = problem_json(problem, today)
        item["project_name"] = names.get(problem.project_code, problem.project_code)
        concerns.setdefault(problem.track, []).append(item)
    return {
        "critical_projects": critical,
        "concerns": concerns,
        "follow_ups": [{**problem_json(p, today), "project_name": names.get(p.project_code, p.project_code)}
                       for p in follow_ups],
        "total": len(attention),
    }


def sprint_history_json(sprints: Iterable[Sprint], today: date, limit: int = 12) -> list[dict[str, Any]]:
    rows = [s for s in sprints if s.start is not None and s.start <= today and
            (s.committed_points is not None or (s.quality is not None and s.quality.has_data))]
    rows.sort(key=lambda s: s.start or today)
    result = []
    for s in rows[-limit:]:
        q = s.quality
        result.append({
            "name": s.name, "start": s.start, "end": s.end, "committed": s.committed_points,
            "completed": s.completed_points,
            "crc": q.total_crc if q else None, "peer_crc": q.peer_crc if q else None,
            "onsite_crc": q.onsite_crc if q else None, "client_crc": q.client_crc if q else None,
            "bouncebacks": q.bouncebacks if q else None, "defects": q.total_defects if q else None,
            "external_defects": q.external_defects if q else None,
            "unplanned_leave": sum(s.unplanned_leave_days.values()) if s.unplanned_leave_days else None,
        })
    return result


_ATT_CODE = {
    AttendanceStatus.PRESENT: "present", AttendanceStatus.MISSED_STANDUP: "missed",
    AttendanceStatus.ON_LEAVE: "leave", AttendanceStatus.PARTIAL_LEAVE: "partial",
    AttendanceStatus.ABSENT: "absent", AttendanceStatus.UNCERTAIN: "uncertain",
    AttendanceStatus.NOT_MENTIONED: "none",
}


def attendance_heatmap(meetings: Sequence[StandupMeeting], people: Sequence[tuple[str, str]],
                       limit: int = 15) -> dict[str, Any]:
    recent = sorted(meetings, key=lambda m: m.meeting_date)[-limit:]
    return {
        "dates": [m.meeting_date for m in recent],
        "rows": [
            {"key": key, "name": name, "cells": [_ATT_CODE[m.attendance_of(key)] for m in recent]}
            for key, name in people
        ],
    }


_STATE_ORDER = {"not_started": 0, "in_progress": 1, "in_review": 2, "in_testing": 3, "done": 4, "unknown": 5}


def items_json(items: Sequence[WorkItem], names: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    names = names or {}
    return [
        {"id": i.item_id, "title": i.title, "status": i.status, "state": i.state.value, "points": i.points,
         "assignees": list(i.assignees), "assignee_names": [names.get(a, a) for a in i.assignees],
         "stretch": i.is_stretch, "type": i.item_type.value,
         "blocked": i.is_blocked, "crc": i.crc_comments, "review_days": i.review_days, "source": i.source.value}
        for i in sorted(items, key=lambda i: (_STATE_ORDER.get(i.state.value, 9), i.item_id))
    ]


def people_json(items: Sequence[WorkItem], names: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """Current-sprint status per assignee: how many stories/points are in each state."""
    names = names or {}
    rows: dict[str, dict[str, Any]] = {}
    for item in items:
        for key in item.assignees or ("",):
            row = rows.setdefault(key, {
                "key": key or None, "name": names.get(key, key) if key else "Unassigned",
                "items": 0, "points": 0.0, "done_points": 0.0, "blocked": 0,
                "states": {state: 0 for state in _STATE_ORDER}, "open_items": [],
            })
            row["items"] += 1
            row["points"] += item.points or 0
            row["states"][item.state.value] = row["states"].get(item.state.value, 0) + 1
            if item.state is WorkState.DONE:
                row["done_points"] += item.points or 0
            else:
                row["open_items"].append({"id": item.item_id, "title": item.title, "status": item.status,
                                          "state": item.state.value, "blocked": item.is_blocked})
            if item.is_blocked:
                row["blocked"] += 1
    result = sorted(rows.values(), key=lambda r: (r["key"] is None, -(r["items"] - r["states"]["done"]), r["name"]))
    for row in result:
        row["open_items"].sort(key=lambda o: (not o["blocked"], _STATE_ORDER.get(o["state"], 9)))
    return result
