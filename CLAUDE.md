# Journaly

Voice journal: users talk 5–10 min/day, the backend transcribes each entry, extracts
structured insights with Claude, and builds weekly/monthly/yearly "Wrapped"-style recaps.

The owner is using this project to **learn backend (FastAPI/Python) and AWS**. Explain the
"why" in code comments and PR summaries; prefer the conventional industry approach over
clever shortcuts.

## Stack and target architecture
- **API:** FastAPI on ECS Fargate behind an ALB. Background work runs on Lambda, triggered
  by SQS and EventBridge. API and workers share one package and one Docker image.
- **Data:** RDS Postgres, SQLAlchemy 2.0 async, and Alembic. Audio goes to S3 and is
  transcribed with AWS Transcribe.
- **AI:** Claude via Bedrock (`AnthropicBedrockMantle`), behind one small wrapper.
  - Numbers (streaks, mood averages, counts) are computed **in SQL**.
  - Claude only writes the narrative.
  - Tests never call a real LLM; use a fake client.
- **Auth:** Cognito. The API verifies Cognito access tokens.
- **Infra:** Terraform. CI/CD runs on GitHub Actions and reaches AWS through OIDC, with no
  long-lived keys.
- **Mobile:** Expo, kept minimal.

## Layout
- `backend/`: FastAPI app, Alembic migrations, tests. See `backend/CLAUDE.md`.
- `.github/workflows/ci.yml`: four parallel jobs: lint, typecheck, test against Postgres 17,
  and Docker build.
- `.claude/`: project agents, skills (`/commit`, `/push`, `/review-commit`) and the opt-in
  commit-gate hook.
- `infra/` (Terraform) and `mobile/` (Expo) come later in the roadmap.

## Commands (run from repo root)
```bash
make up          # api + postgres in Docker (rebuild after dependency changes)
make migrate     # apply Alembic migrations to local Postgres
make check       # lint + typecheck + test, the same as CI. Tests need `make up` first.
make lint / make typecheck / make test
make format      # ruff --fix + ruff format
make revision m="describe change"   # autogenerate a migration, then READ it
make run         # uvicorn with reload, no Docker
```
Local commands run with `JOURNALY_AUTH_MODE=fake`. Call protected routes with
`-H "Authorization: Bearer alice"`.

## How work is done here
- The work follows a numbered roadmap of small PRs (about 200–500 lines each, with tests).
  - Each PR goes on its own branch, `pr-NN-<slug>`, cut from a freshly fetched `origin/main`.
  - Never commit to `main`, and never add new work to a branch whose PR has already merged.
- Finish **one** roadmap PR, verify it, summarize it, then stop and wait for the owner's
  go-ahead before starting the next.
- Before committing, `make lint typecheck test` must pass.
  - Never use `--no-verify`, never force-push, and never `--amend` unless asked.
- Stage files by explicit path. Never stage `.env*` (except `.env.example`), keys,
  `*.tfstate`, or credentials.
- The AI reviews are **opt-in**. Run the `backend-reviewer` or
  `production-readiness-auditor` agents only when the owner asks.

## Guardrails
- Journal content is personal data. Never log transcripts, tokens, or raw LLM/provider
  responses. Store only short error codes in `entries.error_message`.
- Fake auth exists for local/test only. Don't weaken the `Settings` validators that refuse
  it in dev/prod.
- Pin third-party GitHub Actions to a full commit SHA, with a version comment.
- Keep `uv` versions in sync across `backend/Dockerfile` and `ci.yml`.
