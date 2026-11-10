"""local password sign-in (replaces e-mail codes)

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-10 08:00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("ix_login_codes_client_ip", table_name="login_codes")
    op.drop_index("ix_login_codes_created_at", table_name="login_codes")
    op.drop_index("ix_login_codes_email", table_name="login_codes")
    op.drop_table("login_codes")

    op.create_table(
        "user_credentials",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("must_change", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("failed_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("locked_until", sa.DateTime(timezone=True)),
        sa.Column("changed_at", sa.DateTime(timezone=True)),
        sa.Column("sessions_valid_after", sa.DateTime(timezone=True)),
        sa.Column("seed_hash", sa.String(255)),
    )
    op.create_table(
        "login_attempts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("client_ip", sa.String(64)),
        sa.Column("success", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_login_attempts_at", "login_attempts", ["at"])
    op.create_index("ix_login_attempts_client_ip", "login_attempts", ["client_ip"])


def downgrade() -> None:
    op.drop_index("ix_login_attempts_client_ip", table_name="login_attempts")
    op.drop_index("ix_login_attempts_at", table_name="login_attempts")
    op.drop_table("login_attempts")
    op.drop_table("user_credentials")
    op.create_table(
        "login_codes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("used_at", sa.DateTime(timezone=True)),
        sa.Column("client_ip", sa.String(64)),
        sa.Column("sent", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_login_codes_email", "login_codes", ["email"])
    op.create_index("ix_login_codes_created_at", "login_codes", ["created_at"])
    op.create_index("ix_login_codes_client_ip", "login_codes", ["client_ip"])
