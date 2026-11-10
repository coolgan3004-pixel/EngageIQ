from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import date, timedelta

from app.application.dto import (
    ProjectSources,
    ProjectSummary,
    ProjectSyncResult,
    SourceFile,
    SourceStatus,
    SprintMetricsData,
)
from app.application.interfaces import (
    IClock,
    IFileProvider,
    IHistoryRepository,
    IMOMParser,
    IProblemRepository,
    IRuleConfigProvider,
    ISprintMetricsReader,
    ISyncRunRepository,
    StaleSourceError,
)
from app.application.risk_engine.executor import RuleExecutor
from app.application.services.problem_reconciler import ProblemReconciler
from app.application.services.sprint_progress import compute_sprint_progress
from app.domain.entities import ActionItem, Project, Sprint, SprintMembership, StandupMeeting, WorkItem
from app.domain.enums import Priority, SourceKind, SourceState
from app.domain.rules.base import RuleContext
from app.domain.scorecard import Rag, ScorecardInputs, compute_scorecard
from app.domain.team import build_roster, roster_fingerprint

logger = logging.getLogger(__name__)


def _resolve(project: Project, assignees: tuple[str, ...]) -> tuple[str, ...]:
    resolved = []
    for name in assignees:
        resource = project.resource(name) or project.resolve_person(name)
        resolved.append(resource.key if resource else name)
    return tuple(dict.fromkeys(resolved))


def _client_keys(project: Project, assignees: tuple[str, ...]) -> set[str]:
    keys = set()
    for key in assignees:
        resource = project.resource(key) or project.resolve_person(key)
        if resource is not None and resource.is_client:
            keys.add(key)
    return keys


def _without_clients(project: Project, items: list[WorkItem]) -> list[WorkItem]:
    """Client-role people are not part of the delivery team's sprint: drop stories owned only by
    clients and remove clients from shared stories. Unassigned stories stay."""
    kept: list[WorkItem] = []
    for item in items:
        clients = _client_keys(project, item.assignees)
        if not clients:
            kept.append(item)
        elif len(clients) < len(item.assignees):
            kept.append(replace(item, assignees=tuple(a for a in item.assignees if a not in clients)))
    return kept


def decode_text(content: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


@dataclass
class _Collected:
    statuses: list[SourceStatus]
    metrics: SprintMetricsData | None = None
    standups: tuple[StandupMeeting, ...] = ()
    actions: tuple[ActionItem, ...] = ()

    @property
    def available(self) -> frozenset[SourceKind]:
        return frozenset(s.kind for s in self.statuses if s.state is SourceState.OK)

    @property
    def failed(self) -> frozenset[SourceKind]:
        return frozenset(
            s.kind for s in self.statuses if s.state in (SourceState.ERROR, SourceState.UNAVAILABLE)
        )


class SyncProjectUseCase:
    """Read all sources for one project (read-only), persist history, evaluate rules."""

    def __init__(
        self,
        *,
        files: IFileProvider,
        metrics_reader: ISprintMetricsReader,
        mom_parser: IMOMParser,
        history: IHistoryRepository,
        problems: IProblemRepository,
        runs: ISyncRunRepository,
        rules: IRuleConfigProvider,
        executor: RuleExecutor,
        clock: IClock,
    ) -> None:
        self._files = files
        self._metrics_reader = metrics_reader
        self._mom_parser = mom_parser
        self._history = history
        self._problems = problems
        self._runs = runs
        self._rules = rules
        self._executor = executor
        self._clock = clock
        self._reconciler = ProblemReconciler(problems)

    def execute(self, sources: ProjectSources, run_id: int) -> ProjectSyncResult:
        project = sources.project
        today = self._clock.today_for(project)
        self._history.upsert_project(sources, today, sync_team=False)

        collected = _Collected(statuses=[])
        self._collect_metrics(sources, collected)
        team_size: int | None = None
        if collected.metrics is not None:
            # Auto-roster: workbook "Users" emails + names used in the sheets (no manual onboarding).
            project = build_roster(project, collected.metrics.team_emails, collected.metrics.people_seen)
            team_size = len(collected.metrics.team_emails) or None
            resolved = [replace(i, assignees=_resolve(project, i.assignees)) for i in collected.metrics.items]
            kept = _without_clients(project, resolved)
            if len(kept) != len(resolved):
                logger.info("[%s] excluding %d sprint item(s) owned by client-role users",
                            project.code, len(resolved) - len(kept))
            collected.metrics = replace(collected.metrics, items=tuple(kept))
            sources = replace(sources, project=project)
        sources = self._collect_mom(sources, collected, today)
        project = sources.project
        self._history.upsert_project(sources, today)

        sprints = self._merge_sprints(collected)
        current, items = self._current_sprint(collected, sprints, today)
        since = self._history.observe_work_items(project.code, items, today)
        items = [
            replace(i, status_since=i.status_since or since.get(i.item_id)) for i in items
        ]
        source_memberships: list[SprintMembership] = []
        if collected.metrics:
            kept_ids = {i.item_id for i in collected.metrics.items}
            source_memberships.extend(m for m in collected.metrics.memberships if m.item_id in kept_ids)
        self._history.save_memberships(project.code, source_memberships, today)
        self._history.save_sprints(project.code, sprints, today)
        memberships = self._history.load_memberships(project.code)

        scorecard = compute_scorecard(
            ScorecardInputs(
                project=project,
                today=today,
                current_sprint=current,
                current_items=tuple(items),
                sprints=tuple(sprints),
                standups=collected.standups,
                thresholds=sources.thresholds,
                team_size=team_size,
            )
        )
        ctx = RuleContext(
            project=project,
            today=today,
            available_sources=collected.available,
            sprints=tuple(sprints),
            current_sprint=current,
            current_items=tuple(items),
            memberships=tuple(memberships),
            standups=collected.standups,
            action_items=collected.actions,
            scorecard=scorecard,
        )
        result = self._executor.run(
            ctx, self._rules.rules_for(project.code), failed_sources=collected.failed
        )
        self._reconciler.reconcile(
            project.code, result.detections, result.fully_evaluated_rule_ids, today
        )
        self._runs.record_rule_executions(run_id, project.code, result.executions)
        self._runs.record_source_statuses(run_id, project.code, collected.statuses)

        progress = compute_sprint_progress(ctx)
        if progress is not None:
            self._history.save_sprint_snapshot(project.code, progress, today)
        open_problems = self._problems.list_unresolved(project.code)
        counts = {p.name: sum(1 for x in open_problems if x.priority is p) for p in Priority}
        reasons = [r for track in scorecard.tracks if track.status is Rag.RED for r in track.reasons]
        reasons += [r for track in scorecard.tracks if track.status is Rag.AMBER for r in track.reasons]
        summary = ProjectSummary(
            code=project.code,
            name=project.name,
            account=project.account,
            as_of=today,
            health=scorecard.health,
            health_reasons=tuple(reasons[:6]),
            counts=counts,
            sprint=progress,
            sources=tuple(collected.statuses),
            synced_at=self._clock.now(),
            scorecard=scorecard,
            delivery_manager=project.delivery_manager,
            folder=project.folder,
        )
        self._history.save_summary(summary)
        return ProjectSyncResult(project.code, True, summary, len(result.detections))

    def _collect_metrics(self, sources: ProjectSources, out: _Collected) -> None:
        cfg = sources.metrics
        if cfg is None:
            out.statuses.append(
                SourceStatus(SourceKind.SPRINT_METRICS, SourceState.NOT_CONFIGURED, "Not configured")
            )
            return
        try:
            file = self._files.describe(cfg.path)
            qa_content: bytes | None = None
            if cfg.qa_path:
                try:
                    qa_content = self._files.read_bytes(cfg.qa_path)
                except Exception as exc:  # optional source
                    logger.warning("QA capture workbook unreadable for %s: %s", sources.project.code, exc)
            data = self._metrics_reader.read(
                self._files.read_bytes(cfg.path),
                config=cfg,
                mapping=sources.status_mapping,
                project=sources.project,
                reference=file.name,
                qa_content=qa_content,
            )
        except FileNotFoundError:
            out.statuses.append(
                SourceStatus(
                    SourceKind.SPRINT_METRICS,
                    SourceState.UNAVAILABLE,
                    "Sprint metrics workbook not found",
                    cfg.path,
                )
            )
            return
        except Exception as exc:
            logger.exception("Sprint metrics read failed for %s", sources.project.code)
            out.statuses.append(
                SourceStatus(SourceKind.SPRINT_METRICS, SourceState.ERROR, "Could not read workbook", str(exc))
            )
            return
        self._history.record_document(sources.project.code, "sprint_metrics", file, "processed")
        out.metrics = data
        latest = max((s for s in data.sprints if s.end), key=lambda s: s.end or file.modified_at.date(), default=None)
        message = f"{len(data.sprints)} sprints read"
        if latest is not None:
            message += f"; latest {latest.name} ending {latest.end:%d %b %Y}"
        detail = f"{file.name}, modified {file.modified_at:%d %b %Y %H:%M}"
        if data.warnings:
            detail += f"; {len(data.warnings)} warning(s): " + " | ".join(data.warnings[:5])
        out.statuses.append(SourceStatus(SourceKind.SPRINT_METRICS, SourceState.OK, message, detail))

    def _collect_mom(self, sources: ProjectSources, out: _Collected, today: date) -> ProjectSources:
        cfg = sources.mom
        code = sources.project.code
        if cfg is None:
            out.statuses.append(SourceStatus(SourceKind.MOM, SourceState.NOT_CONFIGURED, "Not configured"))
            return sources
        if not self._files.folder_exists(cfg.folder):
            out.statuses.append(
                SourceStatus(SourceKind.MOM, SourceState.UNAVAILABLE, "MOM folder not found", cfg.folder)
            )
            return sources
        day = today
        oldest = day - timedelta(days=cfg.lookback_days)
        new, failed, stale, skipped_old = 0, 0, 0, 0
        try:
            files = self._files.list_files(cfg.folder, cfg.patterns)
        except Exception as exc:
            out.statuses.append(SourceStatus(SourceKind.MOM, SourceState.ERROR, "Could not list MOM folder", str(exc)))
            return sources
        in_window = []
        for file in files:
            hint = self._mom_parser.meeting_date_hint(file.name)
            if hint is not None and (hint < oldest or hint > day):
                skipped_old += 1
                continue
            in_window.append(file)
        sources = self._grow_roster_from_moms(sources, in_window)
        processor = f"{self._mom_parser.label}#{roster_fingerprint(sources.project)}"
        warnings: list[str] = []
        pending = []
        for file in in_window:
            if self._history.is_document_processed(code, file, processor):
                continue
            pending.append(file)
        for index, file in enumerate(pending, 1):
            logger.info("[%s] reading MOM %s/%s: %s", code, index, len(pending), file.name)
            try:
                text = decode_text(self._files.read_bytes(file.path))
                meeting = self._mom_parser.parse(
                    text, project=sources.project, file_name=file.name, source_ref=file.path
                )
                meeting = replace(meeting, extractor=processor)
            except StaleSourceError as exc:
                stale += 1
                warnings.append(f"{file.name}: {exc}")
                self._history.record_document(code, "mom", file, "skipped", str(exc))
                continue
            except Exception as exc:
                failed += 1
                warnings.append(f"{file.name}: {exc}")
                self._history.record_document(code, "mom", file, "failed", str(exc))
                continue
            self._history.save_standup(code, file, meeting)
            new += 1
        out.standups = tuple(
            m
            for m in self._history.load_standups(code, oldest)
            if m.meeting_date <= day
        )
        out.actions = tuple(a for a in self._history.load_action_items(code) if a.raised_on <= day)
        latest = max((m.meeting_date for m in out.standups), default=None)
        message = f"{len(files)} file(s), {new} new"
        if stale:
            message += f", {stale} stale copy(ies) skipped"
        if latest:
            message += f"; latest MOM {latest:%d %b %Y}"
        extractors = sorted({m.extractor.split("#")[0] for m in out.standups})
        if extractors:
            message += f"; parser {', '.join(extractors)}"
        state = SourceState.OK
        if failed and not out.standups:
            state = SourceState.ERROR
        out.statuses.append(
            SourceStatus(SourceKind.MOM, state, message, " | ".join(warnings[:5]) or None)
        )
        return sources

    def _grow_roster_from_moms(self, sources: ProjectSources, files: list[SourceFile]) -> ProjectSources:
        """People giving updates in 2+ recent MOMs join the standup team even if not in 'Users'."""
        counts: dict[str, int] = {}
        for file in files:
            try:
                names = self._mom_parser.candidate_names(decode_text(self._files.read_bytes(file.path)))
            except Exception:
                continue
            for name in names:
                if sources.project.resolve_person(name) is None:
                    counts[name] = counts.get(name, 0) + 1
        frequent = [name for name, count in counts.items() if count >= 2]
        if not frequent:
            return sources
        logger.info("[%s] adding standup participants to roster: %s", sources.project.code, frequent)
        return replace(sources, project=build_roster(sources.project, (), (), frequent))

    @staticmethod
    def _merge_sprints(collected: _Collected) -> list[Sprint]:
        merged: dict[str, Sprint] = {}
        if collected.metrics:
            for sprint in collected.metrics.sprints:
                merged[sprint.key] = sprint
        return sorted(merged.values(), key=lambda s: (s.start is None, s.start, s.key))

    @staticmethod
    def _current_sprint(
        collected: _Collected, sprints: list[Sprint], today: date
    ) -> tuple[Sprint | None, list[WorkItem]]:
        if collected.metrics is None:
            return None, []
        candidates = [s for s in collected.metrics.sprints if s.contains(today)]
        if not candidates:
            return None, []
        current = max(candidates, key=lambda s: (s.start or today, s.key))
        return current, [i for i in collected.metrics.items if i.sprint_key == current.key]
