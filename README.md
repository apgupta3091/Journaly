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
