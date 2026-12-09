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

## Assistant intelligence and reliability verification · 2026-12-09

The baseline was the clean `feature/final-release` checkout at `63c314b4674ea97d20fa30b1b7e0d34d382fdd5b`. The upgrade preserves the monolith, PostgreSQL, FastAPI, React/TypeScript, WebSocket transport, and local Ollama, Canary ONNX, and Piper paths. PostgreSQL’s bundled `pg_trgm` extension is enabled by the migration. The truncated database instruction was interpreted as a fresh disposable database for each workload. [Machine-readable evidence](verification/ai-upgrade-2026-12-09.json)

### Environment and controls

| Item | Observed |
| --- | --- |
| Host and WSL | AMD Ryzen 7 7840HS. WSL exposes four logical processors as two cores with two threads each. The guest reported approximately 3.79 GHz. WSL 3.0.5.0, NAT, Microsoft WSL2 kernel 6.18.58.1 and Ubuntu 26.04.1 LTS. Native Windows build, active power plan, physical RAM and host core allocation were inaccessible. |
| Memory and power | 7.8 GiB visible to WSL and 4.0 GiB free swap. AC online and battery charging during both runs. No paired battery run. WSL, Windows and GPU settings were left as configured. |
| GPU | NVIDIA RTX 3050 Laptop GPU, 6,144 MiB VRAM, host driver 621.47 and CUDA driver interface 13.5. CUDA initialization succeeded. The idle snapshot showed 0% GPU utilization and 241 MiB resident. Host process attribution was unavailable. |
| Docker and application | Docker Engine 29.10.0 and Compose 5.8.0, with four CPUs and 8,330,461,184 bytes visible to Docker. The application Compose backend limit is 4 GiB. The benchmark harness runs FastAPI on WSL with disposable PostgreSQL 16.16 Alpine containers. Python 3.12.16, Node 22.23.5, FastAPI 0.139.0, SQLAlchemy 2.0.51. |
| Speech | ONNX Runtime 1.32.0, ONNX ASR 0.11.0 and INT8 Canary on CPU with four configured intra-op threads. Piper 1.4.2, English Lessac medium, CPU. |
| Model | Configured Qwen3 4B Instruct with temperature 0, thinking disabled, 2,048 context tokens, 180 output tokens and a five-minute default keep-alive. Both optional startup prewarm switches default off. The prior report recorded Q4_K_M, Ollama 0.40.21 and 2.68 GiB residency. The current host timed out, so version, quantization, residency and inference utilization could not be checked live. |
| System load | A late idle sample showed 98% CPU idle, 891 MiB used and 6.9 GiB available RAM. Docker and Codex were the largest persistent guest processes seen in that sample. Across 257 one-second samples spanning verification, guest CPU reached 100% user plus system, free RAM reached about 1.07 GiB, and swap use stayed at zero. These are whole-guest measurements. |

### Entry points and capability verification

Text SSE at `/api/v1/chat/text` and authenticated voice at `/api/v1/ws/voice` use the same planner and PostgreSQL conversation state. History and approval IDs belong to the authenticated conversation. The catalog product Q&A endpoint also provides existing deterministic answers from product labels. The model extracts allowlisted concepts for requests the local grammar cannot classify. Business actions resolve server-side UUIDs and run through the existing commerce services.

| Capability | Support | Execution |
| --- | --- | --- |
| Search, availability, price, dietary tags, brand, package and similar matches | Supported for the documented filters. Named comparisons show the matching listings. Fuzzy matches use a bounded candidate set. | Deterministic for common forms, with model-assisted intent extraction for other phrasing. Approximate cart matches require a selection and confirmation. |
| Ingredients and allergens | Shows recorded product facts and asks for selection when several products match. Coverage depends on the listing. | Deterministic. The response directs users to the current package label and provides no allergen-safety guarantee. |
| Cart and subtotal | Supports viewing, adding, setting and removing quantities, multiple named additions, and recent product references. | Deterministic and model-assisted. A mutation requires confirmation. |
| Orders, tracking and reorder | Lists owned order statuses and can restore a selected prior order to the cart if every line is available. | Deterministic order selection and confirmation for reorder. |
| Addresses and checkout | Existing guided add, edit, remove and checkout flow. A named address can be selected during checkout. | Deterministic and model-assisted checkout entry. Address changes and checkout require confirmation. |
| Saved preferences | Supports dietary tags, preferred brands, package size, a per-package budget and disliked product names. Recommendations use saved filters when requested. Settings supports owner-scoped edits and deletion. | Deterministic. Saving in chat requires an explicit request and confirmation. Free-text legacy facts stay editable and recognized filters are interpreted on read. |
| Seller inventory and reports | Supports inventory and low stock, replenishment and period reports with delivered orders, gross profit, sales and units. Inventory results show up to 15 listings. | Deterministic and model-assisted. Replenishment requires confirmation. |
| Seller fulfillment | Previously internal. The assistant now lists seller-owned fulfillments and can move a selected fulfillment forward one status. | Deterministic. A status update requires confirmation. |
| Context and related requests | Supports displayed product ordinals, a uniquely cheapest product, quantities, filter and budget refinements, paging, pending address selection and resets. Comparison, named cart additions, find-and-add, and cart-to-checkout are bounded. Ambiguous multi-item allocations require clarification. | Deterministic. Up to five operations in a validated plan. Context expires after 15 minutes, drafts after five, approvals after four. Role-version changes invalidate active context. |
| External actions, real payments and open-ended execution | Unsupported. Checkout remains simulated. No general shell, SQL, email or unrestricted tool action is available. | Local rejection or a request for clarification. |

### Text and database measurements

The hand-authored workflow bank passed 59 of 59 offline scenarios in both versions. The candidate ran 101 deterministic turns and 31 confirmations in that bank. The broader 136-case extraction bank was written to probe model wording. On that bank, the original fast path emitted one comparable deterministic classification and matched zero exact cases. The candidate emitted 25 classifications, matched 24 actions and matched all labeled fields on 23. It abstained on 111. End-to-end coverage for arbitrary phrasing depends on a live provider. The configured Ollama probe timed out before extraction. The live-mode workflow invocation still verified 60 of 71 workflows, with 11 depending on unavailable provider output. This is an availability result.

| 10,000-product HTTP workload | Baseline P50 / P95 | Candidate P50 / P95 | Successful requests/s baseline → candidate |
| --- | ---: | ---: | ---: |
| 12 clients, 240 searches | 41.4 / 107.9 ms | 38.1 / 131.7 ms | 231.4 → 241.1 |
| 100 clients, 400 searches | 396.7 / 755.7 ms | 350.1 / 655.7 ms | 212.9 → 241.0 |

All 1,280 measured HTTP requests succeeded. The 12-client P95 regressed in this run, while the 100-client measurement improved. These are single runs per configuration and include OS scheduling and load variance. The SQL benchmark used 30 samples per query. Exact-name, full-text, filtered, and fuzzy-hit P95s were 5.14, 5.93, 4.38 and 4.20 ms. The typo with insufficient similarity produced zero hits at 2.97 ms P95. PostgreSQL executed the fuzzy sort through the 1,318,912-byte GiST index. Candidate-only SQL evidence measures the configured workload and index cost. [PostgreSQL 16 trigram documentation](https://www.postgresql.org/docs/16/pgtrgm.html)

The text benchmark exercised nine turns per fixture, including cart read, search, contextual detail, previews, confirmation, and checkout. The 1, 2, 5, 10 and 20-client runs completed 27, 54, 135, 270 and 540 successful turns with zero rejected, failed or timed-out turns. Throughput ranged from 38.2 turns/s at one client to 120.2 at ten and 104.7 at twenty. At 20 clients, median cart read, contextual product detail, multi-item preview and checkout confirmation took 158, 104, 236 and 187 ms. Distributions by class and supported percentiles are in the evidence. Concurrent stock tests applied all 114 increments, including 60 at 20 clients with a 134.6 ms P95.

### Voice and cancellation

The existing four-command Canary component benchmark reported 9.52% word error rate in both revisions on generated English speech. Median ASR time was 169 ms at baseline and 161 ms in the candidate. Candidate model-load timings were 464 ms for Canary and 264 ms for Piper. This sample measures local component load and recognition, and excludes VAD, routing and playback.

Piper produced three sentences in the component test. Across seven warm repetitions, median time to the first sentence was 57.7 ms, full streaming synthesis was 158.6 ms, and the old full-buffer approach made PCM available after 153.3 ms. Piper synthesizes one sentence at a time, so sentence length and contention affect gains. The service bounds socket writes and playback look-ahead. Chromium played a real Canary/Piper response from a generated WAV fixture and returned to listening. [Piper Python API](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/API_PYTHON.md)

On synthetic 20 ms frames, the adaptive detector ignored a noise burst that produced a false utterance with fixed RMS and returned the quiet command the old detector dropped. It preserved a 250 ms pause in the long fixture. It took approximately 60 ms longer to declare speech on the clean fixture, with 160 ms pre-roll preserving the onset, and returned that utterance about 80 ms sooner. The adaptive pass took 0.7–2.1 ms CPU wall time per fixture in this run. Real human recordings, far-field speech, and microphone echo conditions remain unverified. The tested interruption path is manual, and microphone input is gated during playback.

Browser playback completion and WebSocket receipt of first PCM are separate milestones. The transport client simulates elapsed audio duration before sending its acknowledgement, and the evidence labels that measurement accordingly. The five-slot speech connection limit was unchanged. The timestamping client was identical for the AC baseline and candidate. Each row is one run.

| Voice connections | Baseline first PCM P50 | Candidate first PCM P50 | Candidate accepted / rejected / failed |
| --- | ---: | ---: | ---: |
| 1 | 0.572 s | 0.490 s | 1 / 0 / 0 |
| 2 | — | 0.602 s | 2 / 0 / 0 |
| 5 | 1.293 s | 1.027 s | 5 / 0 / 0 |
| 10 | — | 1.001 s | 5 / 5 / 0 |
| 20 | — | 0.916 s | 5 / 15 / 0 |

The one-session candidate recorded 293 ms from audio fixture end to the ASR event, 125 ms of ASR processing, 53 ms from text to first PCM, 1.642 s to simulated playback completion and 0.48 ms for the playback acknowledgement to restore listening. These samples use a single short intent and generated speech.

| Cancellation case | Evidence |
| --- | --- |
| Active local upstream HTTP | The loopback responder measured 0.25 ms to backend cancellation, 0.29 ms to upstream EOF and 1.83 ms for the next request to complete. The responder implements the transport contract and does not run an inference engine. |
| Queued provider work | Controlled admission tests canceled a queued request before it reached the upstream and observed a subsequent request entering. |
| Windows-host Ollama and live cloud | Ollama was unreachable. Cloud provider handling was exercised with synthetic HTTP responses. Live compute stop, active GPU recovery, VRAM release and provider billing changes remain unverified. A cached model can remain resident independently of inference. |
| ASR and TTS | Cancellation releases the awaiting turn. Once native speech compute has started, it keeps the worker slot until that native call returns. TTS stops requesting subsequent sentences and discards stale turn audio. |
| WebSocket and frontend audio | The transport benchmark measured 0.42 ms to the server’s interrupt acknowledgement after the client received first PCM. The browser exercises playback lifecycle and microphone track release. Physical speaker cessation remains unmeasured. |
| Pending operations | Conversation lease cleanup is covered by the cancellation integration test. Explicit cancellation invalidates pending approval. Approval and rollback use PostgreSQL transactions. A committed operation stays committed. |

### Verification and limits

- `make lint` and `make test` passed, with 57 backend tests and 82.18% statement coverage. Fresh migrations applied and Alembic reported no drift. Vite built successfully.
- Twelve Chromium and Firefox checks passed on WSL. All six WebKit checks passed using the cached Playwright container with the repository’s locked browser version. Native WebKit launch on WSL lacked the host browser libraries. The real Chromium microphone fixture passed separately.
- Bandit passed and npm audit reported zero advisories. The original Python audit flagged the existing Mako advisory, and Mako was updated to the approved 1.4.2. The subsequent per-package audit timed out. A single OSV batch query returned zero advisories for all 87 locked PyPI package-version pairs. The lock check, tests, and lint passed after the update. Compose configuration validated with the voice overlay. [Mako advisory](https://osv.dev/vulnerability/PYSEC-2026-4243) · [OSV batch API](https://google.github.io/osv.dev/post-v1-querybatch/)
- PostgreSQL integration tests cover role and conversation ownership, replay and replaced approvals, all-or-nothing cart updates, checkout conflicts, and state recovery after cancellation. An exhaustive adversarial or production-load assessment remains outside the evidence.
- Provider admission and cooldown, Retry-After, malformed output, role-specific schema rejection and privacy tests use controlled responses. Cloud fallback requires explicit opt-in in both cloud-only and local-first modes. Providers receive only the eligible current request. Current input privacy checks are pattern-based. No test transmitted account records, addresses, or conversation history.
- Prompt shortening, prewarming and alternative model comparisons need a reachable model to measure accuracy, cold/warm latency and resource trade-offs. The existing Qwen settings, schema prompt and CPU-compatible voice stack remain the defaults. Synthetic audio limits the speech accuracy claim. [Ollama chat options](https://docs.ollama.com/api/chat) · [Ollama model residency](https://docs.ollama.com/faq)

Reproduce with `make test-ai AI_ARGS='--provider offline --subset all'`, `make benchmark-assistant`, `make test-voice`, and `make benchmark BENCHMARK_CLIENTS=12 BENCHMARK_REQUESTS=240` or the 100-client, 400-request defaults. Baseline source comes from an archive of the original commit. Each benchmark creates its own temporary PostgreSQL database. No operating-system settings changed.
