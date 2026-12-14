from fastapi.testclient import TestClient

from app.core.config import Environment, Settings
from app.main import create_app


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "environment": "test"}


def test_docs_available_outside_production(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200


def test_docs_hidden_in_production() -> None:
    app = create_app(Settings(environment=Environment.PROD))
    with TestClient(app) as prod_client:
        assert prod_client.get("/docs").status_code == 404
        assert prod_client.get("/openapi.json").status_code == 404
