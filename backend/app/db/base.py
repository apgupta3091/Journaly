"""Declarative base class and shared column mixins for every ORM model."""

from datetime import datetime

from sqlalchemy import DateTime, MetaData, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Give every constraint and index a predictable name. Without this, Postgres picks names,
# and Alembic can't reliably drop or alter those constraints in later migrations.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TimestampMixin:
    """Adds created_at / updated_at columns.

    Postgres fills in both on INSERT. SQLAlchemy refreshes updated_at whenever it UPDATEs the
    row (an UPDATE written in raw SQL would not refresh it).
    """

    # Read server-generated values (created_at, updated_at) back in the same INSERT/UPDATE
    # statement via RETURNING. Without this, SQLAlchemy marks updated_at as "expired" after
    # an UPDATE, and reading it would need a lazy reload, which async sessions can't do.
    __mapper_args__ = {"eager_defaults": True}

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
