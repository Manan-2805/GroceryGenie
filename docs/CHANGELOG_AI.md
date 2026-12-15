# AI implementation changelog

## Schema recovery and safe startup

- Restored SQLAlchemy models described by the tracked revisions, scoped the model-weight ignore rule, and use UTC-aware defaults.
- Removed startup migration, network and destructive seed work. Startup now leaves migration and seed to explicit commands. The reset entry point is retired and the seed uses stable synthetic records without overwriting existing data.
- Replaced Windows-specific Make recipes with portable check and explicit formatting, migration, and seed targets.

## Google sessions and commerce

- Replaced the development and password login paths with Google authorization, revocable opaque sessions, same-origin write checks, and deliberate customer/seller mode switching. Scope chat and WebSocket identity to the authenticated owner.
- Added checkout quotes and idempotent, transactional multi-seller orders. Inventory uses row locks and the order stores immutable item, cost, price, and delivery snapshots. Amounts use fixed-scale decimal INR. The simulated payment status lives on the parent order.
- Share cart and fulfillment rules with other transports, isolate seller fulfillment projections and enforce forward transitions. Customer pages show their combined order with seller fulfillment statuses.
- Added structured grocery fields and PostgreSQL search, scoped product updates, bounded image handling, saved address rules, purchase-backed reviews, seller replies and seller-only sales reports.

## Shared assistant and local speech

- Replaced the two transport-specific orchestration paths with one typed, bounded planner and PostgreSQL conversation state. The planner uses allowlisted operations, scoped records, and at most two cloud requests per turn. Confirmed operations commit with their receipt and duplicate confirmations replay the persisted result.
- Keep address slot-filling local and save durable preferences only after an explicit request and confirmation. Added owner-scoped conversation history, deletion, and preference editing.
- Replaced the voice endpoint and assistant page with a shared conversation and a bounded PCM protocol. Browser playback completion enables listening. Manual interrupt cancels the awaiting task and drops pending playback. Local native inference keeps its worker slot until it stops. Cloud-side cancellation and billing effects require provider verification.
- Removed the retired Redis, graph, vector, and tool paths. PostgreSQL now handles catalog filtering, scoped data, and explicit conversation state.

## Demo and distribution

- Added per-user replay receipts for additive stock and cart requests. The dashboard and CSV render seller-scoped SQL metrics using exact purchase-time amounts. Added storefront label details, seller review replies, deterministic 10,000-product data, and 12 synthetic sales weeks.
- Rebuilt CPU images using the locked dependency graph and unprivileged app processes. Compose initializes a fresh database through a dedicated migration job. Added local benchmarks, a Chromium suite, and gating workflows for coverage, dependencies, scanning, and GHCR publication.


## Release checks

- Replaced the vulnerable distribution layers with a pinned Wolfi Python runtime and patched Alpine nginx. The speech Compose profile provisions model weights in a dedicated volume and mounts them read-only into the backend.
- Bounded long product selection prompts and made the purchase-through-confirmation fixture independent of prior synthetic runs. Added configurable Kimi reasoning effort and completion-token parameter support with mocked transport assertions.

- Send the K2.6-specific token limit and non-thinking mode on the official Moonshot endpoint. K3 retains its configurable low reasoning and completion-token settings. Verified a live read-only K2.6 planning request and added a mocked payload regression test.

## Credential handling

- Build the Compose database connection from separate runtime fields and keep the password redacted in settings. Alembic and the application share the same connection configuration.
- Use GitHub Actions repository secrets on pushes when supplied. Other CI runs generate new masked credentials for disposable databases and signing. Scan staged changes with Gitleaks before committing.

## Final release implementation

- Added a narrow backend intent resolver with role-specific schemas, server-owned entity resolution, structured selections, explicit confirmation, and redaction of stored context from provider requests. Preserved local address and preference flows.
- Added Ollama JSON Schema generation, explicit cloud fallback, pooled bounded requests and live evaluation fixtures. Scoped voice media and playback to turn IDs, added stale-frame rejection, mute and interruption, and preserved local speech execution.
- Added an opaque content system and optical navigation, rebuilt catalog, sign-in, home and assistant, added accessible dialogs and quantity controls, and refreshed session state after authorization failures.
- Added ownership-checked, idempotent reorder using current stock and cart prices. Bounded image processing, validated image URLs, escaped spreadsheet formulas, and tied readiness to the current migration head.
- Centralized local setup, verification, benchmarks and release workflows through Make. Removed obsolete example assets, route metadata, and superseded reports.
- Replaced assertion-based assistant guards with explicit fallbacks and refreshed the approved nginx runtime pin to restore reproducible container builds.
- Timed out stalled microphone setup, separated Vite caches across local stacks, and moved private customer and seller routes into lazy-loaded bundles. Improved grounding for explicit budget and dietary constraints and verified the same extraction cases against local and cloud providers.
- Shortened public catalog database-session lifetimes, measured API traffic with persistent asynchronous clients, reused the CI scanner database, and mounted the existing speech assets read-only in the optional Compose profile.
- Normalized trailing ASR punctuation on deterministic commands and refreshed PostgreSQL catalog statistics after bulk demo seeding. The voice checks now observe playback completion, listening resumption, and ended microphone tracks.

## Final assistant intelligence and reliability upgrade

- Centralized deterministic catalog, cart, reporting, and stock commands. Added bounded database-backed references for search, product and fulfillment selection, cart quantity adjustments, and checkout follow-ups. Expire context after inactivity and scope it to the active role and conversation.
- Added seller fulfillment confirmations, customer reordering, cart subtotals, product facts, and atomic related cart operations. Recheck current cart state, price, package, and dietary constraints when a proposal executes. Retain current ownership, expiry, and replay safeguards.
- Added structured shopping preferences with owner-scoped editing and deletion. Added bounded trigram fallback for name and brand searches, with explicit selection for approximate mutations.
- Added pooled provider admission, cooldowns, Retry-After handling, one safe connection retry, total deadlines, cloud opt-in, private-input handling, and turn timing. Kept Qwen3 4B Instruct and made Ollama residency and model prewarming configurable.
- Added adaptive CPU voice activity detection, sentence-level Piper streaming, turn-scoped playback buffering, and interruption handling. Added speech timings while filtering Piper diagnostics that can include spoken text.
- Extended the offline evaluator, voice benchmarks, and seeded SQL and concurrent assistant benchmarks. Recorded the AC-powered baseline and candidate evidence in the implementation report.

## 2026-12-14 · Final release qualification

Documented a credential-free catalog and owner-operated simulated checkout, seller and assistant walkthrough. The PR image job upgrades the previous seeded catalog and checks its row count and trigram index. Image scans use a local image archive. Only the trusted main publication job receives package write permission; it publishes the verified archive and records both digests.

## 2026-12-15 · GroceryGenie runtime build

Updated the pinned nginx revision in `frontend/Dockerfile.prod` to the available Alpine 3.24 release and documented the approved package change. This restores the existing container build and leaves the application and scan gates intact.
