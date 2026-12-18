# Common developer commands. Run `make help` to list them.
.DEFAULT_GOAL := help
BACKEND := cd backend &&

# Local commands sign requests in with fake auth ("Authorization: Bearer alice") unless you
# set JOURNALY_AUTH_MODE yourself. The app refuses fake auth in dev/prod regardless.
export JOURNALY_AUTH_MODE ?= fake

.PHONY: help install lint format typecheck test check run worker migrate revision up down logs build clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

# ---- Local Python (no Docker) ----
install: ## Install backend dependencies into backend/.venv
	$(BACKEND) uv sync

lint: ## Lint and check formatting
	$(BACKEND) uv run ruff check . && uv run ruff format --check .

format: ## Auto-fix lint issues and format code
	$(BACKEND) uv run ruff check --fix . && uv run ruff format .

typecheck: ## Run mypy
	$(BACKEND) uv run mypy app tests alembic

test: ## Run the test suite (needs Postgres: `make up` first)
	$(BACKEND) uv run pytest

check: lint typecheck test ## Run everything CI runs

run: ## Run the API locally with auto-reload (no Docker)
	$(BACKEND) uv run uvicorn app.main:app --reload

worker: ## Run the queue worker locally (needs JOURNALY_WORKER_QUEUE_URL; Ctrl-C to stop)
	$(BACKEND) uv run python -m app.workers.local

# ---- Database migrations (against Postgres on localhost) ----
migrate: ## Apply all pending migrations
	$(BACKEND) uv run alembic upgrade head

revision: ## Autogenerate a migration from model changes: make revision m="add foo"
	@test -n "$(m)" || (echo 'usage: make revision m="describe the change"' && exit 1)
	$(BACKEND) uv run alembic revision --autogenerate -m "$(m)"

# ---- Docker ----
up: ## Build and start the full stack (api + postgres) in the background
	docker compose up --build -d

down: ## Stop the stack (data in the postgres volume is kept)
	docker compose down

logs: ## Follow logs from all containers
	docker compose logs -f

build: ## Build the production API image
	docker build --target runtime -t journaly-api:local backend

clean: ## Stop the stack AND delete the postgres volume
	docker compose down -v
