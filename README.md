# Journaly

A voice journal: talk for 5–10 minutes a day, get AI-written weekly, monthly, and yearly recaps.

## Local development

Requirements: [uv](https://docs.astral.sh/uv/) and Docker (e.g. OrbStack or Docker Desktop).

```bash
make help      # list commands
make install   # install backend dependencies
make check     # lint + typecheck + tests (what CI runs)
make up        # start api + postgres in Docker -> http://localhost:8000/docs
make down      # stop the stack
```

## AI code review (Claude Code)

On top of the regular pre-commit hooks (ruff, mypy), there's an AI review for Python/FastAPI
best practice, tooling, and system design:

- `/review-commit` in Claude Code runs `make lint typecheck test`, then the `backend-reviewer`
  subagent (`.claude/agents/backend-reviewer.md`) reviews the staged diff. Findings are graded
  MUST-FIX (blocks), SHOULD-FIX, or NIT.
- When Claude runs `git commit`, a hook (`.claude/hooks/require-review.sh`) blocks it until the
  exact staged content has passed review. Commits you make from your own terminal aren't affected.
- To bypass the gate for a session, start Claude with `JOURNALY_SKIP_REVIEW=1 claude`.
- `/commit [hint]` stages your changes (never `.env` or secrets), runs `/review-commit`, and
  commits with a generated message if the review passes.
- `/push [hint]` does `/commit` for any outstanding work, pushes the branch (never to `main`,
  never force), and gives you the PR or compare link.
