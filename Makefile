# Common developer commands. Run `make help` to list them.
.DEFAULT_GOAL := help
BACKEND := cd backend &&

.PHONY: help install lint format typecheck test check run up down logs build clean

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
	$(BACKEND) uv run mypy app tests

test: ## Run the test suite
	$(BACKEND) uv run pytest

check: lint typecheck test ## Run everything CI runs

run: ## Run the API locally with auto-reload (no Docker)
	$(BACKEND) uv run uvicorn app.main:app --reload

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
