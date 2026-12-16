import os

# Runs before conftest.py imports the app. `app.main` builds the app at import time, and the
# default (cognito) auth mode refuses to start without a user pool configured. Tests build
# their own Settings explicitly; this only lets that import succeed when you run plain
# `uv run pytest` instead of `make test`.
os.environ.setdefault("JOURNALY_AUTH_MODE", "fake")
