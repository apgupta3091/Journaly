"""Guards against the models and the migrations drifting apart."""

import asyncio

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.base import Base
from tests.conftest import (
    TEST_DATABASE_URL,
    alembic_config,
    reset_test_database,
    with_database_name,
)


def _diff_against_models(connection: Connection) -> list[object]:
    context = MigrationContext.configure(connection, opts={"compare_type": True})
    return list(compare_metadata(context, Base.metadata))


async def test_models_match_migrations(db_engine: AsyncEngine) -> None:
    """If this fails, you changed a model without adding a migration. Run:
    uv run alembic revision --autogenerate -m "describe the change"
    """
    async with db_engine.connect() as connection:
        diff = await connection.run_sync(_diff_against_models)

    assert diff == []


def test_migrations_upgrade_downgrade_upgrade(migrated_database: str) -> None:
    """Every migration's downgrade() must undo its upgrade().

    Uses its own throwaway database, so a broken migration here can't take down the
    database the other tests share.
    """
    scratch_url = with_database_name(migrated_database, "journaly_migrations_test")
    asyncio.run(reset_test_database(scratch_url))
    config = alembic_config(scratch_url)

    command.upgrade(config, "head")
    command.downgrade(config, "base")
    command.upgrade(config, "head")


def test_reset_refuses_non_test_database() -> None:
    with pytest.raises(RuntimeError, match="Refusing to reset"):
        asyncio.run(reset_test_database(with_database_name(TEST_DATABASE_URL, "journaly")))
