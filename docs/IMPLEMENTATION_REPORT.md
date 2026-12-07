# GroceryGenie local release verification

The working branch is `feature/final-release`, based on `1b4bffad95c324c4030cb80726ca7a348bd1b32b` from `origin/audit/project-recovery`. FastAPI, PostgreSQL, React, Vite, and Docker remain the application stack. The release uses bounded role-specific intent extraction, database-owned prices and identifiers, transactional previews and receipts, turn-scoped voice transport, and reusable storefront surfaces.

## Local review

| Service | Address |
| --- | --- |
| Development frontend | [localhost:5173](http://localhost:5173) |
| FastAPI documentation | [127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) |
| Production-style Docker frontend | [localhost:8080](http://localhost:8080) |

The development stack runs with `make dev` and a synthetic catalog. The existing Google OAuth credentials are configured locally. Google must register the callback for the port used. `POSTGRES_PASSWORD` and `SESSION_SIGNING_KEY` are local values managed by setup. `OLLAMA_URL` uses the verified Windows host gateway. Cloud fallback remains opt-in. Loopback HTTP and the three browser engines were verified from WSL. A native Windows browser and a real Google account sign-in still require user review.

## Verification

| Check | Result |
| --- | --- |
| `make verify` | Ruff, mypy, Prettier, ESLint, TypeScript and Vite build passed |
| PostgreSQL and backend | 43 tests passed, including transaction, role and receipt cases. Fresh migrations applied and Alembic found no drift. Measured statement coverage was 80.90%. |
| Browser | 18 checks passed across Chromium, Firefox and WebKit. The route matrix exercised both roles at 390, 768 and 1440 px in light and dark themes. |
| `make security` | Bandit, pip-audit and npm audit reported no findings |
| `make container-check VOICE=1` | Compose built both images and reported healthy. Trivy 0.76.2 reported zero High or Critical findings on either final image. |
| Real voice | Chromium used a Piper-generated WAV through its microphone input, exercised actual Canary ASR and Piper synthesis, returned to listening after playback, and released the microphone track when stopped. |
| Delivery | GitHub Actions, GHCR, and main-branch verification are pending local approval. |

Desktop and mobile navigation keyboard checks, microphone permission denial, customer checkout and preference confirmation are covered by the browser tests. The frontend has no measured statement-coverage percentage. The keyboard assertions and visual inspection cover the documented cases. Full accessibility conformance, physical devices, and Windows-native browser rendering remain outside this evidence.

## Assistant evaluation

Ollama `0.40.21` at `http://172.23.112.1:11434` served `qwen3:4b-instruct` in Q4_K_M, using native JSON Schema, temperature zero, non-thinking inference, 2,048 context tokens, and a 180-token output cap. Ollama reported about 2.68 GiB model residency in VRAM for the adjusted run. Its API and model were reachable from both WSL and the backend container.

| Evaluation | Result |
| --- | --- |
| Exact intent and parameter cases | Improved from 67/136 to 111/136, including 22/27 held-out cases |
| Intent action alone | 119/136 |
| Live-run transactional workflows | 70/70, including 12/12 requiring a model response |
| Critical intent repetition | 9/9 expected action and quantity across three requests repeated three times |
| Local inference latency | First observed request 8.42 s. Subsequent P50 1.38 s and P95 1.66 s. Median 550 input and 50 output tokens. |
| Configured cloud, held out | 3/27 exact matches and 24 unavailable or invalid outputs. A separate probe received three successful responses followed by HTTP 429. Eleven of 14 workflows passed, including zero of the three requiring the cloud model. |

The fixture bank contains 136 extraction cases and 71 workflow cases. Every fifth case is held out. The 70-workflow live run preceded the addition of a deterministic regression case for trailing punctuation emitted by ASR. The configured cloud estimate for successful probe-bank responses was about $0.00665, excluding requests without usage. Full run summaries and failed case IDs are in [AI evidence](verification/ai-results.json).

## Performance and limits

The catalog benchmark used PostgreSQL with 10,000 synthetic listings and seven rotating grocery searches, each returning up to 20 in-stock items. Immediately after bulk seeding, the 100-client run produced 186 failures out of 400 requests and a 4.28 s P95. Refreshing planner statistics after seeding resolved those failures.

| Catalog workload after refreshing statistics | First request | Warm P50 | Warm P95 | Successful throughput |
| --- | ---: | ---: | ---: | ---: |
| 12 concurrent clients, 240 requests | 62.54 ms | 76.14 ms | 237.38 ms | 120.68 requests/s, 0 failures |
| 100 concurrent clients, 400 requests | 36.70 ms | 729.53 ms | 1,421.48 ms | 115.58 requests/s, 0 failures |

The 12-client workload met the 500 ms target. The stress workload exceeded it. The Docker idle snapshot measured approximately 129 MiB backend, 3.2 MiB nginx, and 30 MiB PostgreSQL. These readings reflect idle containers at one point in time. See [performance evidence](verification/performance.json).

Real local speech transport passed one warm session and five concurrent sessions. End-of-utterance to first PCM measured 0.82 s for the single session and 2.26 s median across five concurrent sessions. Browser playback completion was observed separately. The transport numbers exclude physical speaker onset and cover synthetic English audio. Canceling a wait or stopping playback releases local conversation state. A running speech compute thread holds its slot until it finishes. Ollama-side compute termination was unverified.

Chromium navigation displaced real backdrop edges at zero and 67 px scroll. The test counted nine and eleven changed threshold samples near the rim, respectively, and zero in the center band. Firefox and WebKit used the frosted tier, and increased contrast selected the solid override. The production entry JavaScript was 93.74 kB gzip after splitting private routes. In two 70-frame Chromium scroll samples, optical and frosted P95 frame intervals were 16.8 ms and 33.4 ms. Both samples recorded one interval over 34 ms. Frame-rate observations apply to the recorded headless samples.

| Visual evidence | Before and after |
| --- | --- |
| Marketplace | [Before](verification/market-before.webp) · [After](verification/market-after.webp) |
| Mobile assistant | [Before](verification/assistant-before.webp) · [After](verification/assistant-after.webp) |
| Seller inventory | [Before](verification/inventory-before.webp) · [After](verification/inventory-after.webp) |
| Navigation optics | [Plain backdrop](verification/lens-chromium-baseline-0.png) · [Chromium displaced](verification/lens-chromium-optical-0.png) · [Scrolled](verification/lens-chromium-optical-67.png) · [Frosted](verification/lens-chromium-frosted.png) |
| Browser fallbacks | [Firefox](verification/lens-firefox-fallback.png) · [WebKit](verification/lens-webkit-fallback.png) |

See the [UI material ledger](liquid-glass-audit.md) for the disposition of each surface.

## Release approval

After main contains the approved revision and its workflows pass, the proposed cleanup is the local and remote `audit/project-recovery` and `feature/final-release` branches and the remote `backup/before-wsl-move` branch. Recheck ancestry at deletion time. The backup tip was contained in the audited base at local review.
