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
