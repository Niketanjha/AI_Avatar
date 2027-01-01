"""Phase 2: user_memory + tutor_progress tables, counsellor persona seed.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_memory",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "device_id",
            UUID(as_uuid=True),
            sa.ForeignKey("devices.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("persona_scope", sa.Text(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source_conversation_id", UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_user_memory_device", "user_memory", ["device_id"])

    op.create_table(
        "tutor_progress",
        sa.Column(
            "device_id",
            UUID(as_uuid=True),
            sa.ForeignKey("devices.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("cefr_estimate", sa.Text(), nullable=True),
        sa.Column("error_patterns", JSONB(), nullable=False, server_default="{}"),
        sa.Column("session_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
    )

    op.execute(
        """
        INSERT INTO personas (
            id, display_name, routing_description, model_id, max_tokens, effort,
            prompt_version, guardrail_profile, memory_policy, enabled
        ) VALUES (
            'counsellor',
            'Counsellor',
            'Emotional support: feeling sad, stressed, lonely, anxious, overwhelmed, relationship troubles, wanting to talk about feelings or a hard day.',
            'claude-sonnet-5',
            768,
            NULL,
            'v1',
            'strict',
            'minimal',
            true
        )
        ON CONFLICT (id) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM personas WHERE id = 'counsellor'")
    op.drop_table("tutor_progress")
    op.drop_table("user_memory")
