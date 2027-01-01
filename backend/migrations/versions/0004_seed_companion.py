"""Seed the companion persona (data migration — separate from schema
migrations per ai-workflow-rules).

General friendly conversation in English, Hindi or Hinglish: the behaviour
the Android app had when it called the model directly, now served through the
same guardrails, memory and audit as the other personas.

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO personas (
            id, display_name, routing_description, model_id, max_tokens, effort,
            prompt_version, guardrail_profile, memory_policy, enabled
        ) VALUES (
            'companion',
            'Companion',
            'General friendly conversation and everyday help: casual chat, curiosity questions, facts, ideas, jokes, or talking in Hindi or Hinglish. Anything that is not English-language practice and not emotional support.',
            'claude-sonnet-5',
            512,
            NULL,
            'v1',
            'standard',
            'standard',
            true
        )
        ON CONFLICT (id) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM personas WHERE id = 'companion'")
