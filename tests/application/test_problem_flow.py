from __future__ import annotations

from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.application.dto import ProjectSources, StatusMapping
from app.application.services.problem_reconciler import ProblemReconciler
from app.application.use_cases.get_today_view import GetTodayViewUseCase
from app.domain.enums import Priority, ProblemStatus, SourceKind
from app.domain.problem import Detection
from app.domain.value_objects import Evidence
from app.infrastructure.persistence.database import create_db_engine, create_schema, session_factory
from app.infrastructure.persistence.history_repository import SqlHistoryRepository
from app.infrastructure.persistence.repositories import SqlProblemRepository, SqlSyncRunRepository
from tests.builders import FakeClock, project

D1 = date(2025, 3, 3)
D2 = date(2025, 3, 4)


@pytest.fixture()
def sessions() -> Iterator[sessionmaker[Session]]:
    engine = create_db_engine("sqlite://")
    create_schema(engine)
    factory = session_factory(engine)
    SqlHistoryRepository(factory).upsert_project(ProjectSources(project(), StatusMapping({})), D1)
    yield factory
    engine.dispose()


def det(subject: str, priority: Priority = Priority.P2, rule: str = "R05") -> Detection:
    return Detection(
        project_code="TST", rule_id=rule, rule_version="1.0", subject=subject, priority=priority,
        category="c", title=f"t-{subject}", detail="d", evidence=(Evidence(SourceKind.SPRINT_METRICS, "e"),),
        contact="Tech Lead", recommended_action="a", questions=("q",), due_on=D1,
    )


def test_reconcile_is_idempotent_and_auto_resolves(sessions: sessionmaker[Session]) -> None:
    repo = SqlProblemRepository(sessions)
    rec = ProblemReconciler(repo)
    rec.reconcile("TST", [det("a"), det("b")], frozenset({"R05"}), D1)
    rec.reconcile("TST", [det("a"), det("b")], frozenset({"R05"}), D1)
    assert len(repo.list_unresolved("TST")) == 2

    rec.reconcile("TST", [det("a")], frozenset({"R05"}), D2)
    unresolved = repo.list_unresolved("TST")
    assert [p.subject for p in unresolved] == ["a"]
    resolved = repo.list_resolved_since(D2)
    assert resolved[0].subject == "b"
    events = repo.events(resolved[0].id or 0)
    assert [e.event_type for e in events] == ["detected", "auto_resolved"]


def test_reconcile_keeps_problems_of_rules_not_fully_evaluated(sessions: sessionmaker[Session]) -> None:
    repo = SqlProblemRepository(sessions)
    rec = ProblemReconciler(repo)
    rec.reconcile("TST", [det("a", rule="R03")], frozenset({"R03"}), D1)
    rec.reconcile("TST", [], frozenset(), D2)  # R03 skipped (source down) -> keep
    assert len(repo.list_unresolved("TST")) == 1


def test_today_view_buckets(sessions: sessionmaker[Session]) -> None:
    repo = SqlProblemRepository(sessions)
    rec = ProblemReconciler(repo)
    rec.reconcile("TST", [det("p1", Priority.P1), det("p2"), det("p3", Priority.P3), det("handled")],
                  frozenset({"R05"}), D1)
    handled = repo.get_by_fingerprints(["TST:R05:handled"])["TST:R05:handled"]
    handled.change_status(ProblemStatus.CONTACTED, D1, actor="em", follow_up_on=D2)
    repo.save(handled)

    use_case = GetTodayViewUseCase(
        history=SqlHistoryRepository(sessions), problems=repo, runs=SqlSyncRunRepository(sessions),
        clock=FakeClock(D1),
    )
    view = use_case.execute()
    assert [p.subject for p in view.act_now] == ["p1"]
    assert [p.subject for p in view.attention] == ["p2"]
    assert [p.subject for p in view.fyi] == ["p3"]
    assert [p.subject for p in view.in_hand] == ["handled"]
    assert view.follow_ups == ()

    view_next_day = GetTodayViewUseCase(
        history=SqlHistoryRepository(sessions), problems=repo, runs=SqlSyncRunRepository(sessions),
        clock=FakeClock(D2),
    ).execute()
    assert [p.subject for p in view_next_day.follow_ups] == ["handled"]


def test_today_view_hides_projects_no_longer_discovered(sessions: sessionmaker[Session]) -> None:
    repo = SqlProblemRepository(sessions)
    ProblemReconciler(repo).reconcile("TST", [det("p1", Priority.P1)], frozenset({"R05"}), D1)

    class Catalog:
        def __init__(self, codes: list[str] | None) -> None:
            self.codes = codes

        def load(self) -> list[ProjectSources]:
            if self.codes is None:
                raise OSError("OneDrive not reachable")
            return [ProjectSources(project(code=c), StatusMapping({})) for c in self.codes]

    def view(codes: list[str] | None) -> object:
        return GetTodayViewUseCase(
            history=SqlHistoryRepository(sessions), problems=repo, runs=SqlSyncRunRepository(sessions),
            clock=FakeClock(D1), catalog=Catalog(codes),  # type: ignore[arg-type]
        ).execute()

    assert [p.subject for p in view(["TST"]).act_now] == ["p1"]  # type: ignore[attr-defined]
    assert view(["OTHER"]).act_now == ()  # type: ignore[attr-defined]  # TST was archived
    assert [p.subject for p in view(None).act_now] == ["p1"]  # type: ignore[attr-defined]  # catalog down
