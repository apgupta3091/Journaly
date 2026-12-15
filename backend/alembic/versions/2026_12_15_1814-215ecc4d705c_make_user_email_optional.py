"""make user email optional

Revision ID: 215ecc4d705c
Revises: e2475cb273c4
Create Date: 2026-12-15 18:14:04.588793

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "215ecc4d705c"
down_revision: str | Sequence[str] | None = "e2475cb273c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Cognito access tokens don't carry email by default, so users can exist without one."""
    op.alter_column("users", "email", existing_type=sa.VARCHAR(length=320), nullable=True)


def downgrade() -> None:
    """Fails if any user has no email; backfill those rows before downgrading."""
    op.alter_column("users", "email", existing_type=sa.VARCHAR(length=320), nullable=False)
