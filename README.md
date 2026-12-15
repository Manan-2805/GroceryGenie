# GroceryGenie

GroceryGenie is a grocery marketplace with customer shopping, seller inventory and fulfillment, and a shared text and hands-free voice assistant.

Customers can browse and filter the catalog, manage cart quantities and delivery addresses, review a server-calculated checkout quote, place a simulated order, and add previous purchases back to the cart at current prices. Sellers can manage catalog listings and stock, move their shipments through fulfillment, reply to reviews, and inspect sales reports.

## Architecture & Tech Stack

React sends catalog and order requests to FastAPI. PostgreSQL stores prices, stock, order lines and seller fulfillment. Text and voice share the assistant’s confirmation and business logic. The CPU backend loads optional speech assets from a separate mount. [Backend guide](backend/README.md) · [Frontend guide](frontend/README.md)

## Quick Start / Try the Demo

For the guest catalog, install Docker Compose and Python 3 and run:

```sh
python3 scripts/setup_env.py
docker compose up -d --build --wait
docker compose exec -T backend python -m app.db.seed
```

Open [the local catalog](http://localhost:8080/items). No OAuth client, model or payment service is required to browse. Stop this stack with `docker compose stop` to keep its data.

**Authenticated walkthrough.** For an owner-operated demonstration, use the configured Google callback and synthetic catalog. Add an item to a customer cart, review the quoted prices and confirm the simulated order. In the seller account, open the fulfillment queue and review the order. In the assistant, request a change, inspect the preview and confirm it. GitHub browser-test artifacts show synthetic buyer and seller screens; they expire and are supplementary. Local voice requires downloaded models, a compatible browser and microphone permission.

## Development

Use Node 22, Python 3.12 through uv, Docker with Compose, and Make.

```sh
make setup
make dev
```

Open [GroceryGenie](http://localhost:5173) and [FastAPI docs](http://127.0.0.1:8000/docs). Leave `make dev` running. In a second terminal, `make seed` loads a synthetic catalog. The development database is a private Compose service and persists between runs.

Setup fills missing local `POSTGRES_PASSWORD` and `SESSION_SIGNING_KEY` values in the ignored `.env`. Supply `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` for sign-in. Register the exact callback URI `http://localhost:5173/api/v1/auth/google/callback` with Google. Guest catalog browsing works before sign-in.

### Assistant

In **Text Mode**, enter a request and review the returned products, choices, or preview. In **Voice Mode**, activate the microphone once, speak, and wait for the spoken reply. Listening resumes after playback. You can mute, interrupt, or end the session at any time. The modes share conversation history and pending decisions. Voice uses local English ONNX ASR and Piper models. Provision the models with `make voice-assets` if they are absent.

FastAPI handles supported commands deterministically and uses a model to extract a role-specific intent when needed. PostgreSQL resolves product and account data, calculates prices and availability, and records and validates confirmations. Opaque session cookies refer to revocable database sessions. A signing key protects temporary Google OAuth state. Checkout, cart, and inventory operations use database locks and retry receipts where applicable. The React app renders structured results and confirmation controls.

| Configuration | Environment |
| --- | --- |
| Deterministic assistant | Leave the provider variables empty |
| Ollama only | Set `OLLAMA_URL` to a trusted reachable origin and set or retain `OLLAMA_MODEL=qwen3:4b-instruct` |
| Cloud only | Set `LLM_CLOUD_FALLBACK=true` and configure `LLM_PROVIDERS` with the HTTPS endpoint and provider key |
| Ollama with cloud fallback | Configure both and set `LLM_CLOUD_FALLBACK=true` |

On WSL in NAT mode, the Windows host is usually the address in the default route. Use an Ollama listener that is already reachable on the private network. For Compose, choose an origin reachable from the backend container. The assistant sends only the eligible current request to the model, with no address records or conversation transcript. A private or unsupported request can be handled through the application forms.

Try “find organic milk under 100 rupees”, “add the second one”, or “make it three” in the same conversation. In seller mode, list pending fulfillments and ask to mark a displayed fulfillment as packed. Cart, checkout, restock, and fulfillment changes always present a confirmation first.

Set `OLLAMA_PREWARM=true` or `SPEECH_PREWARM=true` to opt in to startup model loading. `OLLAMA_KEEP_ALIVE` controls model residency. Voice activation and end-of-speech thresholds are configurable in the example environment file.

## Build & Release

`make up` builds and starts the production-style stack at [localhost:8080](http://localhost:8080). It waits for PostgreSQL, migrations, and backend readiness. For production behind a TLS proxy, set `ENV_MODE=production`, the HTTPS frontend and allowed origins, the registered HTTPS Google callback, and a stable signing key. Forward WebSocket upgrades on the same origin. Local Compose runs can use `make up VOICE=1` with the project's local model assets directory.

| Make command | Purpose |
| --- | --- |
| `make test` | Pytest, disposable PostgreSQL, migration drift check and coverage |
| `make browsers` | Install the browser binaries for locked Playwright |
| `make test-browser` | Rerun only the deterministic browser suite |
| `make verify` | Formatting, lint, types, build, database tests and browser workflows |
| `make test-ai` | Run live Ollama and transactional scenarios. Use `AI_ARGS='--provider cloud --subset held-out'` for an intentionally configured cloud run |
| `make test-voice` | Run local ASR/TTS, Chromium WAV microphone scenarios and transport timing |
| `make benchmark` | Measure catalog latency and throughput against isolated seeded PostgreSQL |
| `make benchmark-assistant` | Measure text turn classes, indexed search, checkout, and concurrent stock handling |
| `make security` | Run Bandit and dependency audits |
| `make container-check` | Build, start, check readiness, and scan the runtime images |
| `make logs`, `make down` | Read or stop Compose services |
| `make reset RESET=yes` | Delete only the development Compose database volume |

Playwright needs platform browser libraries. `make verify BROWSERS=chromium,firefox` selects a local subset. CI is configured to run all three engines, scan and start container images, and publish verified main revisions to GHCR. Live inference and speech run separately.

See the [implementation and verification report](docs/IMPLEMENTATION_REPORT.md), [UI audit](docs/liquid-glass-audit.md), and [AI scenarios](backend/eval). Measurements apply to the workload and host described in the report. Payments are simulated, the assistant has a bounded operation set, and voice is English only.


## Configuration & Security

Use the generated local credentials and configure Google OAuth only for signed-in features. Leave cloud planning disabled for a local-only demonstration. A configured hosted provider may receive planning context and charge for API requests. Speech models are downloaded separately; consult their original model cards before reuse.

## Limitations & Deployment Scope

Checkout simulates payment. CPU Linux x64 is the release target. Inspect the main workflow summary for the exact backend and web image digests before pulling. Both images must come from the same verified commit. No external store, payment provider or public account is provisioned by the demo.
