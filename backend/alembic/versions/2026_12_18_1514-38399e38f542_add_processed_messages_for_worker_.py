"""add processed_messages for worker idempotency

Workers record each queue message they finish here, in the same transaction as the work
itself, so a duplicate SQS delivery is recognized and skipped. See app/workers/processing.py.

Revision ID: 38399e38f542
Revises: dcac7cddc682
Create Date: 2026-12-18 15:14:16.293187

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "38399e38f542"
down_revision: str | Sequence[str] | None = "dcac7cddc682"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "processed_messages",
        sa.Column("message_type", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column(
            "processed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        # The primary key is the duplicate check: a second insert of the same
        # (message_type, idempotency_key) conflicts instead of creating a row.
        sa.PrimaryKeyConstraint(
            "message_type", "idempotency_key", name=op.f("pk_processed_messages")
        ),
    )


def downgrade() -> None:
    op.drop_table("processed_messages")
