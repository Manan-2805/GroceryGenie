#!/usr/bin/env bash
set -euo pipefail

project_dir=$(pwd)
read -r -a BROWSER_TEST_ARGS <<< "${GROCERY_BROWSER_TEST_ARGS:-}"
export PYTHONPATH="$project_dir/backend${PYTHONPATH:+:$PYTHONPATH}"
local_api_port=${GROCERY_API_PORT:-8000}
local_web_port=${GROCERY_WEB_PORT:-5173}
backend_pid=
frontend_pid=
test_container=

stop_local() {
    if [[ -n "$frontend_pid" ]]; then
        kill "$frontend_pid" 2>/dev/null || true
        wait "$frontend_pid" 2>/dev/null || true
    fi
    if [[ -n "$backend_pid" ]]; then
        kill "$backend_pid" 2>/dev/null || true
        wait "$backend_pid" 2>/dev/null || true
    fi
    if [[ -n "$test_container" ]]; then
        docker stop "$test_container" >/dev/null
    fi
}
trap stop_local EXIT
trap 'exit 130' INT TERM

backend() {
    (cd "$project_dir/backend" && uv run --locked "$@")
}

prepare() {
    backend alembic upgrade head
}
start_apps() {
    (
        cd "$project_dir/backend"
        exec uv run --locked uvicorn app.main:app --host 127.0.0.1 --port "$local_api_port" \
            --ws-max-size 8196 --ws-max-queue 4 --no-access-log
    ) &
    backend_pid=$!
    (
        cd "$project_dir/frontend"
        export GROCERY_VITE_CACHE="node_modules/.cache/grocergenie-vite-$local_web_port"
        export GROCERY_VITE_PROXY="http://127.0.0.1:$local_api_port"
        exec node node_modules/vite/bin/vite.js --host 127.0.0.1 --port "$local_web_port" --strictPort
    ) &
    frontend_pid=$!
    curl --retry 20 --retry-connrefused --retry-delay 1 --max-time 3 --fail --silent \
        "$FRONTEND_URL/api/v1/health" >/dev/null
}

export MODELS_DIR=${MODELS_DIR:-"$project_dir/models"}
export FRONTEND_URL="http://localhost:$local_web_port"
export ALLOWED_ORIGINS="$FRONTEND_URL,http://127.0.0.1:$local_web_port"
export GOOGLE_REDIRECT_URI="$FRONTEND_URL/api/v1/auth/google/callback"
export ENV_MODE=development

case "${1:-}" in
    dev)
        # Development and production-style Compose runs own separate databases.
        docker compose -p grocergenie-dev -f compose.yaml -f compose.dev.yaml up -d --wait postgres
        export DB_HOST=127.0.0.1 DB_USER=grocery DB_NAME=grocergenie DB_PORT=${GROCERY_DB_PORT:-55433}
        # The Compose database and the existing root dotenv share the same password.
        export DATABASE_URL=
        prepare
        start_apps
        wait -n "$backend_pid" "$frontend_pid"
        ;;
    test|verify|browser|voice|benchmark|assistant-benchmark|ai)
        export POSTGRES_PASSWORD="$(openssl rand -hex 32)"
        export SESSION_SIGNING_KEY="$(openssl rand -hex 32)"
        test_container="grocergenie-test-$(openssl rand -hex 5)"
        docker run --detach --rm --name "$test_container" \
            --publish 127.0.0.1::5432 --tmpfs /var/lib/postgresql/data \
            -e POSTGRES_PASSWORD -e POSTGRES_USER=grocery -e POSTGRES_DB=grocergenie_test \
            postgres:16.16-alpine >/dev/null
        db_port=$(docker port "$test_container" 5432/tcp)
        export DATABASE_URL="postgresql+asyncpg://grocery:$POSTGRES_PASSWORD@127.0.0.1:${db_port##*:}/grocergenie_test"
        export TEST_DATABASE_URL="$DATABASE_URL"
        # Deterministic and speech checks never contact model providers.
        if [[ "$1" != ai ]]; then
            export OLLAMA_URL= LLM_PROVIDERS= LLM_CLOUD_FALLBACK=false
        fi
        timeout 60 bash -c 'until docker exec "$1" pg_isready -q -h 127.0.0.1 -U grocery -d grocergenie_test; do sleep 1; done' _ "$test_container"
        prepare
        case "$1" in
            test|verify)
                backend alembic check
                backend pytest --cov=app --cov-report=term-missing --cov-fail-under=80
                ;;
        esac
        if [[ "$1" == ai ]]; then
            shift
            backend python -m eval.evaluate "$@"
        elif [[ "$1" == assistant-benchmark ]]; then
            shift
            backend python -m app.db.seed
            backend python ../scripts/benchmark_assistant.py "$@"
        elif [[ "$1" != test ]]; then
            backend python -m app.db.seed
            start_apps
            export E2E_BASE_URL="$FRONTEND_URL" RUN_E2E=1
            case "$1" in
                verify|browser) backend pytest -o addopts= -m 'not real_voice' tests/e2e "${BROWSER_TEST_ARGS[@]}" ;;
                voice)
                    export RUN_REAL_VOICE=1
                    backend pytest -o addopts= -m real_voice tests/e2e
                    for concurrency in 1 2 5 10 20; do
                        backend python ../scripts/benchmark_voice_session.py --url "ws://127.0.0.1:$local_api_port/api/v1/ws/voice" --origin "$FRONTEND_URL" --sessions "$concurrency"
                    done
                    backend python ../scripts/benchmark_voice_session.py --url "ws://127.0.0.1:$local_api_port/api/v1/ws/voice" --origin "$FRONTEND_URL" --interrupt
                    backend python ../scripts/benchmark_voice_components.py
                    ;;
                benchmark) backend python ../scripts/benchmark_catalog.py --url "http://127.0.0.1:$local_api_port" --clients "${BENCHMARK_CLIENTS:-100}" --requests "${BENCHMARK_REQUESTS:-400}" ;;
            esac
        fi
        ;;
    *) exit 2 ;;
esac
