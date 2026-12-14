.DEFAULT_GOAL := help
export UV_PROJECT_ENVIRONMENT ?= $(CURDIR)/backend/.venv/grocery
UV = cd backend && uv run --locked
COMPOSE = docker compose $(if $(filter 1,$(VOICE)),-f compose.yaml -f compose.voice.yaml)
DEV_COMPOSE = docker compose -p grocergenie-dev -f compose.yaml -f compose.dev.yaml
AI_ARGS ?= --provider local --subset all
BROWSERS ?= chromium,firefox,webkit

.PHONY: help setup dev up down logs reset seed lint test verify browsers test-browser test-ai test-voice voice-assets benchmark benchmark-assistant security container-check
help:
	@printf '%s\n' 'setup       Install locked dependencies and prepare local credentials' \
		'dev         Start Vite, FastAPI and a private development database' \
		'up          Start production-style containers (VOICE=1 enables speech models volume)' \
		'down        Stop both Compose projects and retain data' \
		'logs        Follow production-style container logs' \
		'reset       Erase development database (RESET=yes)' \
		'seed        Load the sample catalog into the running development database' \
		'test        Run backend and disposable PostgreSQL tests with coverage' \
		'browsers    Install the locked Playwright browsers' \
		'verify      Run lint, build, coverage and browser verification' \
		'test-browser Run only the deterministic browser checks' \
		'test-ai     Evaluate one configured live model (AI_ARGS controls selection)' \
		'voice-assets Download the documented local English speech models' \
		'test-voice  Run the real speech and Chromium microphone fixture checks' \
		'benchmark   Benchmark a seeded disposable marketplace' \
		'benchmark-assistant Run isolated assistant workloads and SQL query measurements' \
		'security    Run Python and npm dependency audits and Bandit' \
		'container-check Build, start, and scan the runtime images'

.env:
	@python3 scripts/setup_env.py

setup:
	@python3 scripts/setup_env.py
	cd backend && uv sync --locked
	cd frontend && npm ci

dev: .env
	bash scripts/local.sh dev

up: .env
	$(COMPOSE) up -d --build --wait

down: .env
	$(DEV_COMPOSE) down
	$(COMPOSE) down

logs: .env
	$(COMPOSE) logs -f

reset: .env
	@test "$(RESET)" = yes || { printf '%s\n' 'Set RESET=yes to delete the grocergenie-dev database volume.' >&2; exit 2; }
	$(DEV_COMPOSE) down --volumes

seed: .env
	cd backend && DATABASE_URL= DB_HOST=127.0.0.1 DB_PORT=$${GROCERY_DB_PORT:-55433} DB_USER=grocery DB_NAME=grocergenie uv run --locked python -m app.db.seed

lint:
	$(UV) ruff check app tests eval ../scripts
	$(UV) ruff format --check app tests eval ../scripts
	$(UV) mypy --strict --explicit-package-bases app
	cd frontend && npm exec -- prettier --check 'src/**/*.{ts,tsx,css}'
	cd frontend && npm run check

test:
	bash scripts/local.sh test

browsers:
	$(UV) playwright install chromium firefox webkit

verify: lint
	cd frontend && npm run build
	E2E_BROWSERS="$(BROWSERS)" bash scripts/local.sh verify

test-browser:
	E2E_BROWSERS="$(BROWSERS)" bash scripts/local.sh browser

test-ai: .env
	@bash scripts/local.sh ai $(AI_ARGS)

voice-assets:
	$(UV) python ../scripts/voice_assets.py --directory ../models

test-voice:
	bash scripts/local.sh voice

benchmark:
	bash scripts/local.sh benchmark

benchmark-assistant:
	bash scripts/local.sh assistant-benchmark $(ASSISTANT_BENCHMARK_ARGS)

security:
	$(UV) bandit -c pyproject.toml -r app
	$(UV) pip-audit
	cd frontend && npm audit

container-check: up
	@curl --silent --show-error --fail "http://localhost:$${WEB_PORT:-8080}/health/ready"
	@mkdir -p "$${TRIVY_CACHE_DIR:-$(CURDIR)/.cache/trivy}"
	@set -eu; archive=$$(mktemp); trap 'rm -f "$$archive"' EXIT; \
	for image in grocergenie-backend:local grocergenie-web:local; do \
		docker save "$$image" -o "$$archive"; \
		docker run --rm -v "$$archive:/scan/image.tar:ro" \
			-v "$${TRIVY_CACHE_DIR:-$(CURDIR)/.cache/trivy}:/root/.cache/trivy" \
			aquasec/trivy:0.76.2 image --input /scan/image.tar --scanners vuln,secret \
			--severity HIGH,CRITICAL --timeout 4m --exit-code 1; \
	done
