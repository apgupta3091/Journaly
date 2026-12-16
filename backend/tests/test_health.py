from collections.abc import AsyncIterator

from fastapi.testclient import TestClient
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Environment, Settings
from app.db.session import create_engine, create_sessionmaker, get_db_session
from app.main import create_app
from tests.conftest import make_settings


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "environment": "test"}


def test_docs_available_outside_production(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200


def test_docs_hidden_in_production() -> None:
    prod = make_settings(
        environment=Environment.PROD,
        database_url="postgresql+asyncpg://app:secret@db:5432/journaly",
    )
    app = create_app(prod)
    with TestClient(app) as prod_client:
        assert prod_client.get("/docs").status_code == 404
        assert prod_client.get("/openapi.json").status_code == 404


def test_readiness_through_real_app_startup(migrated_database: str, client: TestClient) -> None:
    """No dependency overrides for the DB: exercises the lifespan-created engine and the real
    get_db_session dependency. (TestClient runs startup/shutdown; ASGITransport doesn't.)
    """
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


async def test_readiness_ok_when_database_reachable(async_client: AsyncClient) -> None:
    response = await async_client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


async def test_readiness_503_when_database_unreachable(settings: Settings) -> None:
    # Port 1 has nothing listening, so connecting fails immediately.
    unreachable = settings.model_copy(
        update={"database_url": "postgresql+asyncpg://nobody:nopass@127.0.0.1:1/nodb"}
    )
    app = create_app(unreachable)
    engine = create_engine(unreachable)

    async def broken_session() -> AsyncIterator[AsyncSession]:
        async with create_sessionmaker(engine)() as session:
            yield session

    app.dependency_overrides[get_db_session] = broken_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health/ready")
    await engine.dispose()

    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
