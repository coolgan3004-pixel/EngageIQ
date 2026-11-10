"""Composition root: wires infrastructure adapters into application use cases (no AI, no Jira)."""

from __future__ import annotations

import os
from dataclasses import dataclass

from app.application.dto import SyncRunResult
from app.application.risk_engine.executor import RuleExecutor
from app.application.use_cases.get_today_view import GetTodayViewUseCase
from app.application.use_cases.manage_access import AccessService
from app.application.use_cases.passwords import PasswordService
from app.application.use_cases.sync_portfolio import SyncPortfolioUseCase
from app.application.use_cases.sync_project import SyncProjectUseCase
from app.application.use_cases.update_problem_status import UpdateProblemStatusUseCase
from app.domain.rules.catalog import builtin_rules
from app.infrastructure.clock import SystemClock
from app.infrastructure.config.data_source import DataSourceStore
from app.infrastructure.config.portfolio import PortfolioConfigRepository
from app.infrastructure.config.settings import Settings, get_settings
from app.infrastructure.excel.metrics_reader import ExcelSprintMetricsReader
from app.infrastructure.files.graph_provider import GraphFileProvider, RoutingFileProvider
from app.infrastructure.files.local_provider import LocalFileProvider
from app.infrastructure.files.upload_store import UploadLimits, UploadStore
from app.infrastructure.logging_config import configure_logging
from app.infrastructure.mom.rule_based_parser import RuleBasedMOMParser
from app.infrastructure.persistence.access_repository import SqlAccessRepository, SqlCredentialRepository
from app.infrastructure.persistence.database import (
    create_db_engine,
    create_schema,
    migrate,
    session_factory,
)
from app.infrastructure.persistence.history_repository import SqlHistoryRepository
from app.infrastructure.persistence.repositories import SqlProblemRepository, SqlSyncRunRepository
from app.infrastructure.security.passwords import ScryptPasswordHasher


@dataclass
class Container:
    settings: Settings
    clock: SystemClock
    config: PortfolioConfigRepository
    data_source: DataSourceStore
    uploads: UploadStore
    history: SqlHistoryRepository
    problems: SqlProblemRepository
    runs: SqlSyncRunRepository
    executor: RuleExecutor
    sync: SyncPortfolioUseCase
    today_view: GetTodayViewUseCase
    update_status: UpdateProblemStatusUseCase
    access: AccessService
    passwords: PasswordService

    def apply_data_source(self) -> None:
        """Point discovery at the active root (another process - UI or scheduler - may have changed it)."""
        self.config.set_root(self.data_source.get().active_root)

    def run_daily(self, trigger: str = "manual", only_project: str | None = None) -> SyncRunResult:
        """Discover projects, read every source (read-only), score the three tracks, run rules."""
        self.apply_data_source()
        return self.sync.execute(trigger=trigger, only_project=only_project)


def _files(settings: Settings) -> RoutingFileProvider:
    graph = None
    if (
        settings.graph_tenant_id
        and settings.graph_client_id
        and settings.graph_client_secret
        and settings.graph_drive_id
    ):
        graph = GraphFileProvider(
            tenant_id=settings.graph_tenant_id,
            client_id=settings.graph_client_id,
            client_secret=settings.graph_client_secret.get_secret_value(),
            drive_id=settings.graph_drive_id,
        )
    return RoutingFileProvider(LocalFileProvider(), graph)


def build_container(settings: Settings | None = None, *, use_migrations: bool = True) -> Container:
    settings = settings or get_settings()
    configure_logging(settings.log_dir, settings.log_level)
    engine = create_db_engine(settings.database_url, sqlite_journal_mode=settings.sqlite_journal_mode)
    if use_migrations:
        migrate(settings.database_url)
    else:
        create_schema(engine)
    sessions = session_factory(engine)

    data_source = DataSourceStore(settings.data_dir / "data_source.json", settings.onedrive_root)
    root = data_source.get().active_root
    variables = dict(os.environ)
    if root:
        variables["ENGAGEIQ_ONEDRIVE_ROOT"] = root
    config = PortfolioConfigRepository(settings.config_dir, root, variables)
    uploads = UploadStore(
        settings.data_dir / "uploads",
        keep=settings.upload_keep,
        limits=UploadLimits(max_files=settings.upload_max_files,
                            max_extracted_bytes=settings.upload_max_extracted_mb * 1024 * 1024),
    )
    clock = SystemClock(settings.today, settings.sync_timezone)
    history = SqlHistoryRepository(sessions)
    problems = SqlProblemRepository(sessions)
    runs = SqlSyncRunRepository(sessions)
    executor = RuleExecutor(builtin_rules())
    sync_project = SyncProjectUseCase(
        files=_files(settings),
        metrics_reader=ExcelSprintMetricsReader(),
        mom_parser=RuleBasedMOMParser(),
        history=history,
        problems=problems,
        runs=runs,
        rules=config,
        executor=executor,
        clock=clock,
    )
    access = AccessService(
        SqlAccessRepository(sessions),
        admin_emails=settings.admin_email_set,
        allowed_domains=settings.allowed_domain_set,
        allow_local=settings.allow_local_identity,
    )
    passwords = PasswordService(
        SqlCredentialRepository(sessions), ScryptPasswordHasher(), access,
        admin_password_hash=settings.admin_password_hash.get_secret_value() if settings.admin_password_hash else None,
    )
    passwords.seed_bootstrap_admins()
    return Container(
        settings=settings,
        clock=clock,
        config=config,
        data_source=data_source,
        uploads=uploads,
        history=history,
        problems=problems,
        runs=runs,
        executor=executor,
        sync=SyncPortfolioUseCase(catalog=config, sync_project=sync_project, runs=runs, clock=clock),
        today_view=GetTodayViewUseCase(history=history, problems=problems, runs=runs, clock=clock, catalog=config),
        update_status=UpdateProblemStatusUseCase(problems=problems, catalog=config, clock=clock),
        access=access,
        passwords=passwords,
    )
