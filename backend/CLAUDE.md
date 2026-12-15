# Backend (FastAPI)

Python 3.12, managed with `uv` (`uv add <pkg>` / `uv add --dev <pkg>`; commit `uv.lock`,
CI runs `uv sync --locked`). Ruff (line length 100) and **mypy strict** must pass on
`app tests alembic`.

## Code map
- `app/main.py`: `create_app(settings)` factory.
  - The lifespan creates per-process resources and stores them on `app.state`: the DB
    engine/sessionmaker, an `httpx2.AsyncClient`, and the token verifier.
- `app/core/config.py`: `Settings` (pydantic-settings, `JOURNALY_` env prefix).
  - Read config through `Depends(get_settings)`, never from `os.environ`.
  - Settings validators fail startup on dangerous combinations. Add one whenever you add a
    config value that could be unsafe.
- `app/api/router.py`: mounts feature routers under `/api/v1`. Routes live in
  `app/api/routes/`. `/health` stays outside the prefix and must never touch the DB.
- `app/auth/`: authentication.
  - `jwks.py`: Cognito key cache.
  - `tokens.py`: `CognitoTokenVerifier` / `FakeTokenVerifier`.
  - `dependencies.py`: `get_current_user` / `CurrentUser`.
- `app/services/`: business logic that takes an `AsyncSession`. Routes stay thin.
- `app/schemas/`: Pydantic request/response models. Never return ORM objects directly, and
  never expose `cognito_sub`.
- `app/models/`: SQLAlchemy models. Import every new model in `app/models/__init__.py`.
- `app/db/`: `Base` (with the naming convention), `TimestampMixin`, engine/session helpers.

## Conventions
- **Auth:** protect a route by taking `user: CurrentUser`.
  - Scope every query to `user.id`. Ownership checks are not optional.
  - Return 404, not 403, for another user's resource.
  - `get_current_user` may commit the session (first request creates the user row), so
    routes commit their own work explicitly.
- **Async DB:** relationships use `lazy="raise"`. Load them with `selectinload`/`joinedload`;
  never rely on lazy loading.
- **Enums:** store them as VARCHAR + CHECK via `_enum_column` in `models/entry.py`, not as
  native Postgres ENUMs.
- **Migrations:** change the model, run `make revision m="..."`, then read and tidy the
  file. Write a real `downgrade()`. `tests/test_migrations.py` fails if models and
  migrations drift apart.
- **Errors:** log details server-side and send clients generic messages. 401 responses
  carry `WWW-Authenticate`. An outage of one of *our* dependencies (DB, JWKS) is a 503,
  not a 401/500.
- **Explaining:** comment *why*, briefly, in plain language. The owner is learning from
  this code.

## Tests
- `pytest` with `asyncio_mode=auto`, against real Postgres (`journaly_test`, which is reset
  and migrated once per run). The reset refuses any database not ending in `_test`.
- Fixtures (`tests/conftest.py`):
  - `client`: TestClient, which runs the lifespan. Use it for no-DB/startup tests.
  - `async_client`: app in the test's event loop with `get_db_session` and
    `get_token_verifier` overridden. Use it for DB-backed endpoints.
  - `db_session`: rolled back after each test. `commit()` inside it is safe.
  - `make_token(**claims)`: a signed Cognito-style access token. Pass `None` for a claim
    to drop it.
  - `jwks_endpoint`: a fake JWKS that counts calls. Set `.fail = True` to simulate an
    outage.
  - `make_settings(**overrides)`: test Settings in cognito mode.
- Mock AWS with `moto` and the LLM with a fake client. Tests must not hit the network.
- Every endpoint test should cover the unauthenticated case and the other-user case.
