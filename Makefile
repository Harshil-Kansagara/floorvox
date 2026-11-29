.PHONY: install run test lint fmt docker deploy seed

install:   ## Install dependencies (uv)
	uv sync

run:       ## Run the app locally with reload
	uv run floorvox

test:      ## Run unit + integration tests
	uv run pytest -q

lint:      ## Lint and check formatting
	uv run ruff check . && uv run ruff format --check .

fmt:       ## Auto-fix lint and format
	uv run ruff check --fix . && uv run ruff format .

seed:      ## Reset the demo plant in Firestore (Step 3)
	uv run python -m seed.seed
