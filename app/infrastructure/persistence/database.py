from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.infrastructure.persistence.models import Base

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def create_db_engine(url: str, *, sqlite_journal_mode: str = "WAL") -> Engine:
    kwargs: dict[str, Any] = {"future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
        if ":memory:" in url or url == "sqlite://":
            kwargs["poolclass"] = StaticPool
        else:
            db_path = url.split("///", 1)[-1]
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        # WAL needs shared memory and does not work on network shares (Azure App Service /home);
        # use DELETE there (ENGAGEIQ_SQLITE_JOURNAL_MODE=DELETE).
        journal = sqlite_journal_mode.upper() if sqlite_journal_mode.upper() in {"WAL", "DELETE", "TRUNCATE"} else "WAL"

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_connection: Any, _: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute(f"PRAGMA journal_mode={journal}")
            cursor.close()

    return engine


def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def migrate(url: str) -> None:
    """Apply Alembic migrations (production path)."""
    from alembic import command
    from alembic.config import Config

    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", url)
    config.attributes["explicit_url"] = True
    command.upgrade(config, "head")


def create_schema(engine: Engine) -> None:
    """Create tables directly (tests / in-memory databases only)."""
    Base.metadata.create_all(engine)
