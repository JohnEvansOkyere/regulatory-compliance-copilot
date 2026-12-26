# Single entry point for humans, coding agents, and CI.
# Agents: `make check` is the definition-of-done gate. Do not report a task complete unless it passes.

.DEFAULT_GOAL := help
SHELL := /bin/bash
APP := financial_docs_copilot.main:app

.PHONY: help setup setup-embeddings fmt lint typecheck test test-integration test-realcorpus corpus-report check run ui up down migrate eval eval-local graph notebooks notebooks-check clean

help: ## List targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

setup: ## Install deps into .venv (uv) and copy .env if missing
	uv sync
	@test -f .env || cp .env.example .env

setup-embeddings: ## Add the optional local models (sentence-transformers, CPU-only torch)
	uv sync --group embeddings

fmt: ## Auto-format and auto-fix lint
	uv run ruff format .
	uv run ruff check --fix .

lint: ## Lint + format check (no changes)
	uv run ruff check .
	uv run ruff format --check .

typecheck: ## mypy --strict on src/
	uv run mypy

test: ## Unit + architecture tests (no external services)
	uv run pytest -m "not integration and not eval and not realcorpus"

test-integration: ## Tests needing Postgres etc. Run `make up` first
	uv run pytest -m integration

test-realcorpus: ## M2-AT7/AT8 on the downloaded real corpus (skips without it; OCR needs tesseract)
	uv run pytest -m realcorpus -rs

corpus-report: ## Ingest the real corpus in memory and write evals/reports/m2_real_corpus.md
	uv run python scripts/corpus_report.py

check: lint typecheck test ## DEFINITION OF DONE: lint + types + tests

run: ## Start API with reload on http://127.0.0.1:8000 (docs at /docs)
	uv run uvicorn $(APP) --reload --host 127.0.0.1 --port 8000

ui: ## Streamlit testing screen on http://127.0.0.1:8501 (run `make run` first)
	PYTHONPATH=. uv run --group ui streamlit run ui/app.py --server.address 127.0.0.1 --browser.gatherUsageStats false

up: ## Start Postgres/pgvector (add --profile worker for Redis)
	docker compose up -d --wait

migrate: ## Apply database migrations (Alembic) to DATABASE_URL
	uv run alembic upgrade head

down: ## Stop local services (data volume kept)
	docker compose down

eval: ## Retrieval and answer evals, offline (CI): reports in evals/reports/, exit code = gates
	uv run python -m financial_docs_copilot.evals
	uv run python -m financial_docs_copilot.evals.answers

eval-local: ## Published retrieval eval: local models on a temporary Postgres database (needs make up)
	uv run --group embeddings python -m financial_docs_copilot.evals --profile local --index postgres

graph: ## Regenerate docs/generated/graph.md from the compiled agent graph
	uv run python -m financial_docs_copilot.agents.graph

notebooks: ## Open the learning notebooks (one per finished phase) in the browser
	uv run --group notebooks jupyter lab notebooks

notebooks-check: ## Run every notebook from start to finish on copies; fails if a lesson is no longer true
	@out=$$(mktemp -d) && ls notebooks/*.ipynb | xargs -P 4 -I{} \
		uv run --group notebooks jupyter nbconvert --to notebook --execute --log-level ERROR --output-dir $$out {} \
		&& echo "All notebooks ran cleanly."; status=$$?; rm -rf "$$out"; exit $$status

clean: ## Remove caches (keeps .venv and data)
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
