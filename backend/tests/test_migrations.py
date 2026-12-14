"""Guards against the models and the migrations drifting apart."""

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.base import Base
from tests.conftest import alembic_config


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


def test_migrations_downgrade_and_upgrade_cleanly(migrated_database: str) -> None:
    config = alembic_config(migrated_database)
    command.downgrade(config, "base")
    command.upgrade(config, "head")
