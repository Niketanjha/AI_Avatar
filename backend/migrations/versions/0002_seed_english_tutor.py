"""Seed the english_tutor persona (data migration — separate from schema
migrations per ai-workflow-rules).

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO personas (
            id, display_name, routing_description, model_id, max_tokens, effort,
            prompt_version, guardrail_profile, memory_policy, enabled
        ) VALUES (
            'english_tutor',
            'English Tutor',
            'Learning or practising English: conversation practice, grammar corrections, vocabulary questions, pronunciation of words, language-level assessment.',
            'claude-sonnet-5',
            1024,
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
    op.execute("DELETE FROM personas WHERE id = 'english_tutor'")
