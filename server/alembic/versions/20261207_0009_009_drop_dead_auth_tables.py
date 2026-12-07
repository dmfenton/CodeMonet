"""Drop the dead invite-code and magic-link tables; retire users.password_hash.

Sign-in has been Fenton Identity's alone since the platform auth move (docs/auth.md): no code
reads or writes invite_codes or magic_link_tokens, and a user row holds no usable password.
The two tables go now. users.password_hash gets a server default so this release stops writing
it while the previous release (which still writes and reads it) keeps working; a follow-up
migration drops the column after this one ships (code_monet.db.models.RETIRED_COLUMNS).

Revision ID: 009
Revises: 008
Create Date: 2026-12-07

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "009"
down_revision: str | None = "008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table("magic_link_tokens")
    op.drop_table("invite_codes")
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "password_hash",
            existing_type=sa.String(length=255),
            existing_nullable=False,
            server_default="!",
        )


def downgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "password_hash",
            existing_type=sa.String(length=255),
            existing_nullable=False,
            server_default=None,
        )
    op.create_table(
        "invite_codes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("used_by_user_id", sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(["used_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_invite_codes_code", "invite_codes", ["code"], unique=True)
    op.create_table(
        "magic_link_tokens",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("token", sa.String(length=64), nullable=False),
        sa.Column("code", sa.String(length=6), nullable=False, server_default="000000"),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("platform", sa.String(length=10), nullable=False, server_default="app"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_magic_link_tokens_token", "magic_link_tokens", ["token"], unique=True)
    op.create_index("ix_magic_link_tokens_email", "magic_link_tokens", ["email"], unique=False)
    op.create_index("ix_magic_link_tokens_code", "magic_link_tokens", ["code"], unique=False)
