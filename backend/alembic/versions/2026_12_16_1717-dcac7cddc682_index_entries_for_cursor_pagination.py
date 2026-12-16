"""index entries for cursor pagination

Replaces ix_entries_user_id_entry_date with a wider index that also covers the entry list's
sort order (entry_date, created_at, id). The new index still starts with (user_id,
entry_date), so date-range queries keep using it and the old index becomes redundant.

Revision ID: dcac7cddc682
Revises: 215ecc4d705c
Create Date: 2026-12-16 17:17:39.416535

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "dcac7cddc682"
down_revision: str | Sequence[str] | None = "215ecc4d705c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Note for later: a plain CREATE INDEX locks the table against writes while it builds. That's
# instant on today's tiny table. On a big production table you'd use
# postgresql_concurrently=True inside op.get_context().autocommit_block() instead.


def upgrade() -> None:
    # Create the new index before dropping the old one, so queries always have one to use.
    op.create_index(
        "ix_entries_user_id_entry_date_created_at_id",
        "entries",
        ["user_id", "entry_date", "created_at", "id"],
    )
    op.drop_index("ix_entries_user_id_entry_date", table_name="entries")


def downgrade() -> None:
    op.create_index("ix_entries_user_id_entry_date", "entries", ["user_id", "entry_date"])
    op.drop_index("ix_entries_user_id_entry_date_created_at_id", table_name="entries")
