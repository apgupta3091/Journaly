# Journaly

[![CI](https://github.com/apgupta3091/Journaly/actions/workflows/ci.yml/badge.svg)](https://github.com/apgupta3091/Journaly/actions/workflows/ci.yml)

A voice journal: talk for 5–10 minutes a day, get AI-written weekly, monthly, and yearly recaps.

## Local development

Requirements: [uv](https://docs.astral.sh/uv/) and Docker (e.g. OrbStack or Docker Desktop).

```bash
make help      # list commands
make install   # install backend dependencies
make up        # start api + postgres in Docker -> http://localhost:8000/docs
make migrate   # apply database migrations
make check     # lint + typecheck + tests (tests need Postgres running)
make down      # stop the stack
```

### Changing the database schema

1. Edit or add a model in `backend/app/models/` (and import it in `app/models/__init__.py`).
2. `make revision m="describe the change"` autogenerates a migration in `backend/alembic/versions/`.
3. Read the generated file. Autogenerate is a draft, not gospel.
4. `make migrate` applies it. `tests/test_migrations.py` fails if models and migrations disagree.

## Authentication

Every `/api/v1` route that depends on `CurrentUser` needs `Authorization: Bearer <token>`.

- **Cognito mode** (the default, and the only mode allowed in `dev`/`prod`): the token must be
  a Cognito **access token** from our user pool and app client. The API checks the RS256
  signature against Cognito's public keys (cached in memory), plus expiry, issuer,
  `token_use` and `client_id`. Set `JOURNALY_COGNITO_USER_POOL_ID` and
  `JOURNALY_COGNITO_APP_CLIENT_ID`.
- **Fake mode** (local/test only): the token is just a user ID. `make run`, `make up` and
  `.env.example` turn it on:

  ```bash
  curl -H "Authorization: Bearer alice" localhost:8000/api/v1/me
  ```

There's no sign-up endpoint. Cognito owns accounts, and a user's row in `users` is created on
their first authenticated request.

## Continuous integration

`.github/workflows/ci.yml` runs on every pull request and every push to `main`. It has four
parallel jobs:

| Job | What it runs |
| --- | --- |
| Lint | `make lint` (ruff), plus the commit-gate hook tests in `.claude/hooks/` |
| Typecheck | `make typecheck` (mypy, strict) |
| Test | `make test` against a Postgres 17 service container |
| Docker build | builds the `runtime` image (no push) to catch a broken `Dockerfile` |

Dependencies are installed with `uv sync --locked`. If `uv.lock` is out of date with
`pyproject.toml`, CI fails instead of silently resolving new versions; fix it with `uv lock`.
Actions are pinned to commit SHAs. When you bump one, update the SHA and the version comment
together. To mirror CI locally, run `make up` and then `make check`.

## AI code review (Claude Code)

On top of the regular pre-commit hooks (ruff, mypy), there's an **opt-in** AI review for
Python/FastAPI best practice, tooling, and system design. It never runs unless you ask:

- `/review-commit` in Claude Code runs `make lint typecheck test`, then the `backend-reviewer`
  subagent (`.claude/agents/backend-reviewer.md`) reviews the staged diff. Findings are graded
  MUST-FIX (blocks), SHOULD-FIX, or NIT.
- Commit gate, **off by default**: start Claude with `JOURNALY_REQUIRE_REVIEW=1 claude` to turn
  it on. A hook (`.claude/hooks/require_review.py`, needs `python3`) then blocks Claude's
  `git commit` until the exact staged tree has passed review. It also rejects commits combined with
  staging commands, commits using `-a`/`-i`/`-o`/paths/`--amend`/`--no-verify`, and anything
  that looks like a commit it can't verify. It clears the approval after each commit. Commits you
  make from your own terminal aren't affected. Gate tests:
  `python3 -m unittest discover -s .claude/hooks -p 'test_*.py'`.
- `/commit [hint]` stages your changes (never `.env` or secrets), runs lint/typecheck/tests, and
  commits with a generated message. Add `review` to the hint (`/commit review`) to also run the
  AI review.
- `/push [hint]` does `/commit` for any outstanding work, pushes the branch (never to `main`,
  never force), and gives you the PR or compare link.
