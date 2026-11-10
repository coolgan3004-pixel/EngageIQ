from __future__ import annotations

import logging

from app.application.dto import ProjectSyncResult, SyncRunResult
from app.application.interfaces import IClock, IProjectCatalog, ISyncRunRepository
from app.application.use_cases.sync_project import SyncProjectUseCase

logger = logging.getLogger(__name__)


class SyncPortfolioUseCase:
    """Daily pipeline across all configured projects. One project's failure never stops the rest.

    Idempotent: re-running on the same day refreshes facts without duplicating problems.
    """

    def __init__(
        self,
        *,
        catalog: IProjectCatalog,
        sync_project: SyncProjectUseCase,
        runs: ISyncRunRepository,
        clock: IClock,
    ) -> None:
        self._catalog = catalog
        self._sync_project = sync_project
        self._runs = runs
        self._clock = clock

    def execute(self, trigger: str = "manual", only_project: str | None = None) -> SyncRunResult:
        started = self._clock.now()
        run_id = self._runs.start(self._clock.today(), trigger, started)
        results: list[ProjectSyncResult] = []
        try:
            projects = self._catalog.load()
        except Exception as exc:
            logger.exception("Project configuration could not be loaded")
            self._runs.finish(run_id, "failed", self._clock.now(), f"config error: {exc}")
            raise
        for sources in projects:
            code = sources.project.code
            if only_project and code != only_project:
                continue
            try:
                results.append(self._sync_project.execute(sources, run_id))
                logger.info("Synced project %s", code)
            except Exception as exc:
                logger.exception("Sync failed for project %s", code)
                results.append(ProjectSyncResult(code, False, None, 0, str(exc)))
        failed = [r for r in results if not r.ok]
        status = "succeeded" if not failed else ("failed" if len(failed) == len(results) else "partial")
        message = f"{len(results) - len(failed)}/{len(results)} project(s) synced"
        finished = self._clock.now()
        self._runs.finish(run_id, status, finished, message)
        return SyncRunResult(run_id, self._clock.today(), started, finished, tuple(results))
