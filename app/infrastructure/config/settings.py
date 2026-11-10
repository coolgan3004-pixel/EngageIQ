from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Environment-based configuration. Secrets come only from env vars / .env (never code)."""

    model_config = SettingsConfigDict(
        env_prefix="ENGAGEIQ_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    config_dir: Path = PROJECT_ROOT / "config"
    database_url: str = f"sqlite:///{(PROJECT_ROOT / 'data' / 'database' / 'engageiq.db').as_posix()}"
    log_dir: Path = PROJECT_ROOT / "data" / "logs"
    log_level: str = "INFO"
    # EngageIQ's own working data: the data source chosen in the UI and extracted ZIP uploads.
    data_dir: Path = PROJECT_ROOT / "data"

    # Simulated "today" for backtesting against historical data. Shown in the UI.
    today: date | None = None

    # Default projects root (sub-folder per project). The folder chosen in Settings overrides it.
    onedrive_root: str | None = None

    # ZIP upload limits (on-demand analysis).
    upload_max_mb: int = 300
    upload_max_files: int = 20000
    upload_max_extracted_mb: int = 2000
    upload_keep: int = 3

    graph_tenant_id: str | None = None
    graph_client_id: str | None = None
    graph_client_secret: SecretStr | None = None
    graph_drive_id: str | None = None

    sync_cron: str = "30 7 * * 1-5"
    sync_timezone: str = "Asia/Kolkata"

    api_key: SecretStr | None = None
    # Interactive API docs (/docs, /openapi.json). Keep off on a hosted server.
    api_docs: bool = False

    # --- Access control. People sign in in the dashboard with their e-mail + password (stored in
    # this app's own database as scrypt hashes); admins grant access in "Users & access". The
    # dashboard passes the signed-in user to the API in a short-lived token signed with this shared
    # secret (same value in web/.env.local).
    identity_secret: SecretStr | None = None
    # Comma-separated. Always admins (cannot be removed in the UI) - the first admin(s).
    admin_emails: str = ""
    # Initial password of the admin(s) above, as a hash (python scripts/hash_password.py). Applied
    # when it changes, so re-deploying with a new hash resets a forgotten admin password.
    admin_password_hash: SecretStr | None = None
    # Comma-separated e-mail domains that may be given access.
    allowed_domains: str = "relevantz.com"
    # Accept the dashboard's "local mode" identities (laptop use without sign-in).
    # Never enable on a hosted server.
    allow_local_identity: bool = False

    # SQLite journal mode: WAL locally; DELETE on network storage (Azure App Service /home).
    sqlite_journal_mode: str = "WAL"

    @property
    def admin_email_set(self) -> frozenset[str]:
        return frozenset(e.strip().lower() for e in self.admin_emails.split(",") if e.strip())

    @property
    def allowed_domain_set(self) -> frozenset[str]:
        return frozenset(d.strip().lower().lstrip("@") for d in self.allowed_domains.split(",") if d.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
