from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from app.domain.enums import HealthStatus, ProblemStatus, SourceKind, SourceState
from app.domain.scorecard import Rag
from tests.integration.onedrive import build_tree, make_container


def test_daily_pipeline_end_to_end(tmp_path: Path) -> None:
    build_tree(tmp_path)
    c = make_container(tmp_path, date(2025, 3, 12))
    result = c.run_daily(trigger="test")
    by_code = {p.project_code: p for p in result.projects}
    assert set(by_code) == {"TST", "BRK"}  # Archive excluded in portfolio.yaml

    # A broken project never stops the others.
    brk = by_code["BRK"]
    assert brk.ok and brk.summary is not None
    brk_sources = {s.kind: s.state for s in brk.summary.sources}
    assert brk_sources[SourceKind.SPRINT_METRICS] is SourceState.UNAVAILABLE
    assert brk.summary.health is HealthStatus.UNKNOWN

    tst = by_code["TST"].summary
    assert tst is not None and tst.name == "Test Project" and tst.delivery_manager == "Dee"
    sources = {s.kind: s.state for s in tst.sources}
    assert sources == {SourceKind.SPRINT_METRICS: SourceState.OK, SourceKind.MOM: SourceState.OK}
    assert tst.sprint is not None and tst.sprint.name == "TST Sprint 5"

    card = tst.scorecard
    assert card is not None
    assert card.commitment.status is Rag.RED  # 0 of 25 points done on day 8/10
    assert card.delivery.status is Rag.RED and card.delivery.metric("crc").value == 14  # type: ignore[union-attr]
    assert card.resource.status is Rag.RED  # 1 of 3 absent
    assert card.team_size == 3
    assert {p.key for p in card.people} == {"raj_kumar", "kalaivani_v", "srinivasu_p"}
    assert card.health_score is not None and tst.health is HealthStatus.CRITICAL
    assert tst.health_reasons

    view = c.today_view.execute("TST")
    problems = (*view.act_now, *view.attention, *view.fyi)
    rules = {p.rule_id for p in problems}
    assert {"R01", "R08", "R18", "R19", "R20", "R21"} <= rules
    absence = next(p for p in problems if p.rule_id == "R08")
    assert absence.subject == "person:raj_kumar" and len(absence.evidence) == 3
    assert next(p for p in problems if p.rule_id == "R19").track == "delivery"

    stored = {s.code: s for s in c.history.latest_summaries()}
    assert stored["TST"].scorecard is not None and stored["TST"].health_score == card.health_score

    # Idempotent: a second run the same day creates no duplicates.
    count = len(c.problems.list_unresolved("TST"))
    c.run_daily(trigger="test")
    assert len(c.problems.list_unresolved("TST")) == count


def test_follow_up_and_resolution_across_days(tmp_path: Path) -> None:
    build_tree(tmp_path)
    day1 = make_container(tmp_path, date(2025, 3, 12))
    day1.run_daily()
    absence = next(p for p in day1.today_view.execute("TST").attention if p.rule_id == "R08")
    assert absence.id is not None
    day1.update_status.execute(absence.id, ProblemStatus.CONTACTED, actor="em", note="Called PL")
    assert absence.id in {p.id for p in day1.today_view.execute("TST").in_hand}

    # Next day Raj is back: the MOM shows him working -> the problem auto-resolves.
    (tmp_path / "OneDrive" / "TST" / "MOM" / "TST-mom-13-Mar-2025.txt").write_text(
        "1.Raj - Working on #101\n2.Kalai - Working on #102\n3.Srini - Working on #100\n", encoding="utf-8")
    day2 = make_container(tmp_path, date(2025, 3, 13))
    day2.run_daily()
    assert absence.id in {p.id for p in day2.today_view.execute("TST").recently_resolved}
    events = [e.event_type for e in day2.update_status.history(absence.id)]
    assert events == ["detected", "status_changed", "auto_resolved"]


def test_only_project_filter(tmp_path: Path) -> None:
    build_tree(tmp_path)
    c = make_container(tmp_path, date(2025, 3, 12))
    result = c.run_daily(only_project="TST")
    assert [p.project_code for p in result.projects] == ["TST"] and result.ok


def test_client_role_users_are_left_out_of_the_sprint(tmp_path: Path) -> None:
    _, config = build_tree(tmp_path)
    (config / "projects" / "TST.json").write_text(json.dumps({"team": [
        {"name": "Srinivasu P", "email": "srinivasu.p@corp.com", "aliases": ["Srini"], "role": "Client"},
    ]}), encoding="utf-8")
    c = make_container(tmp_path, date(2025, 3, 12))
    tst = next(p for p in c.run_daily(only_project="TST").projects).summary
    assert tst is not None and tst.sprint is not None and tst.scorecard is not None
    items = c.history.sprint_items("TST", tst.sprint.key)
    assert {i.item_id for i in items} == {"101", "102"}  # #100 belongs to the client user
    assert tst.sprint.open_items == 2
    assert "srinivasu_p" not in {p.key for p in tst.scorecard.people}  # not in attendance either
    assert tst.scorecard.resource.metric("team_size").value == 2  # type: ignore[union-attr]
