"""JSON (de)serialisation helpers for persisted value objects."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict
from datetime import date, datetime
from typing import Any

from app.application.dto import ProjectSummary, SourceStatus, SprintProgress
from app.domain.entities import SprintQuality
from app.domain.enums import AttendanceStatus, HealthStatus, SourceKind, SourceState
from app.domain.scorecard import Metric, PersonPresence, Rag, Scorecard, Track, TrackScore
from app.domain.value_objects import Evidence


def dumps(value: Any) -> str:
    return json.dumps(value, default=_default, ensure_ascii=False)


def _default(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"Not serialisable: {type(value)!r}")


def _date(value: Any) -> date | None:
    return date.fromisoformat(value) if value else None


def evidence_to_json(evidence: tuple[Evidence, ...]) -> str:
    return dumps(
        [
            {"source": e.source.value, "summary": e.summary, "reference": e.reference, "observed_on": e.observed_on}
            for e in evidence
        ]
    )


def evidence_from_json(raw: str) -> tuple[Evidence, ...]:
    return tuple(
        Evidence(
            source=SourceKind(e["source"]),
            summary=e["summary"],
            reference=e.get("reference"),
            observed_on=_date(e.get("observed_on")),
        )
        for e in json.loads(raw or "[]")
    )


# ------------------------------------------------------------------ sprint stats
def sprint_stats_to_json(quality: SprintQuality | None, unplanned: Mapping[str, float],
                         planned: float | None) -> str:
    return dumps({"quality": asdict(quality) if quality else None, "unplanned": dict(unplanned),
                  "planned": planned})


def sprint_stats_from_json(raw: str | None) -> tuple[SprintQuality | None, dict[str, float], float | None]:
    data = json.loads(raw or "{}")
    quality = SprintQuality(**data["quality"]) if data.get("quality") else None
    return quality, dict(data.get("unplanned") or {}), data.get("planned")


# ------------------------------------------------------------------ scorecard
def scorecard_to_dict(card: Scorecard) -> dict[str, Any]:
    def track(t: TrackScore) -> dict[str, Any]:
        return {
            "track": t.track.value, "status": t.status.value, "score": t.score, "headline": t.headline,
            "reasons": list(t.reasons), "as_of": t.as_of,
            "metrics": [
                {"key": m.key, "label": m.label, "value": m.value, "unit": m.unit, "status": m.status.value,
                 "hint": m.hint}
                for m in t.metrics
            ],
        }

    return {
        "commitment": track(card.commitment), "delivery": track(card.delivery), "resource": track(card.resource),
        "health_score": card.health_score, "health": card.health.value, "team_size": card.team_size,
        "people": [
            {"key": p.key, "name": p.name, "today": p.today.value, "missed_streak": p.missed_streak,
             "away_streak": p.away_streak, "critical": p.critical}
            for p in card.people
        ],
    }


def scorecard_from_dict(data: Mapping[str, Any]) -> Scorecard:
    def track(t: Mapping[str, Any]) -> TrackScore:
        return TrackScore(
            track=Track(t["track"]), status=Rag(t["status"]), score=t.get("score"), headline=t.get("headline", ""),
            reasons=tuple(t.get("reasons", [])), as_of=t.get("as_of"),
            metrics=tuple(
                Metric(m["key"], m["label"], m.get("value"), m.get("unit", ""), Rag(m.get("status", "no_data")),
                       m.get("hint"))
                for m in t.get("metrics", [])
            ),
        )

    return Scorecard(
        commitment=track(data["commitment"]), delivery=track(data["delivery"]), resource=track(data["resource"]),
        health_score=data.get("health_score"), health=HealthStatus(data.get("health", "unknown")),
        team_size=int(data.get("team_size", 0)),
        people=tuple(
            PersonPresence(p["key"], p["name"], AttendanceStatus(p["today"]), p["missed_streak"],
                           p["away_streak"], p["critical"])
            for p in data.get("people", [])
        ),
    )


# ------------------------------------------------------------------ project summary
def summary_to_json(summary: ProjectSummary) -> str:
    sprint = summary.sprint
    return dumps(
        {
            "code": summary.code,
            "name": summary.name,
            "account": summary.account,
            "as_of": summary.as_of,
            "health": summary.health.value,
            "health_reasons": list(summary.health_reasons),
            "counts": dict(summary.counts),
            "synced_at": summary.synced_at,
            "delivery_manager": summary.delivery_manager,
            "folder": summary.folder,
            "scorecard": scorecard_to_dict(summary.scorecard) if summary.scorecard else None,
            "sprint": None
            if sprint is None
            else {
                "key": sprint.key, "name": sprint.name, "start": sprint.start, "end": sprint.end,
                "day_number": sprint.day_number, "total_days": sprint.total_days,
                "remaining_days": sprint.remaining_days, "committed_points": sprint.committed_points,
                "done_points": sprint.done_points, "testing_points": sprint.testing_points,
                "open_items": sprint.open_items, "source": sprint.source.value,
            },
            "sources": [
                {"kind": s.kind.value, "state": s.state.value, "message": s.message, "detail": s.detail}
                for s in summary.sources
            ],
        }
    )


def summary_from_json(raw: str) -> ProjectSummary:
    data = json.loads(raw)
    sprint_data = data.get("sprint")
    sprint = (
        None
        if sprint_data is None
        else SprintProgress(
            key=sprint_data["key"], name=sprint_data["name"], start=_date(sprint_data.get("start")),
            end=_date(sprint_data.get("end")), day_number=sprint_data["day_number"],
            total_days=sprint_data["total_days"], remaining_days=sprint_data["remaining_days"],
            committed_points=sprint_data["committed_points"], done_points=sprint_data["done_points"],
            testing_points=sprint_data["testing_points"], open_items=sprint_data["open_items"],
            source=SourceKind(sprint_data["source"]),
        )
    )
    synced = data.get("synced_at")
    card = data.get("scorecard")
    return ProjectSummary(
        code=data["code"],
        name=data["name"],
        account=data["account"],
        as_of=date.fromisoformat(data["as_of"]),
        health=HealthStatus(data["health"]),
        health_reasons=tuple(data.get("health_reasons", [])),
        counts=data.get("counts", {}),
        sprint=sprint,
        sources=tuple(
            SourceStatus(SourceKind(s["kind"]), SourceState(s["state"]), s["message"], s.get("detail"))
            for s in data.get("sources", [])
        ),
        synced_at=datetime.fromisoformat(synced) if synced else None,
        scorecard=scorecard_from_dict(card) if card else None,
        delivery_manager=data.get("delivery_manager"),
        folder=data.get("folder"),
    )
