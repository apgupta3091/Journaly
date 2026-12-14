"""Async database engine and per-request sessions.

The engine (a connection pool) is created once at app startup and stored on ``app.state``.
Each request gets its own short-lived ``AsyncSession`` from the ``get_db_session``
dependency. Tests override that dependency to use a session wrapped in a transaction that
gets rolled back.
"""

from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(
        settings.database_url,
        pool_size=settings.database_pool_size,
        max_overflow=settings.database_max_overflow,
        # Check that a pooled connection is still alive before using it. RDS can drop idle
        # connections, e.g. during maintenance or a failover.
        pool_pre_ping=True,
        connect_args={
            # asyncpg options: give up connecting after N seconds, and cancel any single
            # query that runs longer than M seconds.
            "timeout": settings.database_connect_timeout,
            "command_timeout": settings.database_command_timeout,
        },
    )


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    # expire_on_commit=False: objects stay readable after commit. Otherwise, reading an
    # attribute would trigger a lazy reload, which async SQLAlchemy can't do implicitly.
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request, always closed afterwards."""
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        yield session
