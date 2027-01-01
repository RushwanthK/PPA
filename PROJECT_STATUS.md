# Project Status

## Current Overall Status

Basis: branch `perf/add-request-diagnostics` at commit `306bdb8` (November 23, 2026). **This branch is the production branch** for both Vercel and Render (not `main`, which is 13+ commits behind). The Phase 3 work is committed, pushed and deployed: migration `0557b33bd281` is applied on Supabase, Vercel serves the new frontend and the new backend is deployed manually on Render.

**Update, November 27, 2026: everything is deployed from `feature/ai-assistant`.**

- **What is live from that branch:** Vercel (frontend with the PPA Assistant), the Flask backend on Render, the new AI service on Render (`https://ppa-ai-service.onrender.com`, Docker, free instance), and the Supabase `ai` schema with its restricted login `ppa_ai_app`.
- **Branches:** `perf/add-request-diagnostics` was the production branch until then; the owner decides later whether to merge `feature/ai-assistant` into it. CI is **not** triggered automatically on `feature/ai-assistant`, by the owner's choice; it is run manually with Actions → PPA CI → Run workflow on that branch.
- **Status:** the owner is testing the live assistant for a few days.


PPA is an established full-stack personal finance application and a structured learning project for Full Stack Engineering and DevOps. It is used daily with real financial data, so every change goes through a manual review, commit and deployment step.

### Completed Foundations

- Full-stack application using React, Flask, SQLAlchemy and PostgreSQL
- JWT authentication and the existing financial modules
- Dockerized backend, frontend and PostgreSQL development environment
- Docker volumes, networking and Docker Compose
- Git/GitHub workflow and repository safety practices
- GitHub Actions CI foundation
- Opt-in backend request/SQL timing diagnostics
- Server-side bank transaction search/filtering and cursor pagination
- Optional Redis cache-aside for dashboard aggregates

### Current Phase — Phase 3: Automated Testing and Auth/API Security

Phase 3 was widened on November 22, 2026 so that the public app's security is hardened before testing is declared complete:

| Part | Scope | Status |
|---|---|---|
| 3A | Full backend regression and fixes | ✅ Done and deployed |
| 3B | Auth/API security: rate limiting, JWT lifecycle, request limits, CORS, error replies, dependencies | ✅ Done and deployed, `TRUSTED_PROXY_COUNT=3` (refresh tokens deliberately deferred) |
| 3C | Frontend automated tests | ✅ Done and deployed |
| 3D | CI runs both test suites; documentation updated | ✅ First green run on the production branch (November 23, 2026) |

**Local verification (November 23, 2026):**

- Backend: `pytest` → `465 passed, 5 warnings` (the five known `datetime.utcnow()` deprecation warnings).
- Frontend: `npm test -- --watchAll=false` → `201 passed` in 14 test suites.
- Frontend production build: `CI=true npm run build` → compiled successfully.
- `pip-audit` on `requirements.txt` → no known vulnerabilities.
- Rate limiting was also checked against a real local Redis 8 instance (per-IP, per-account and registration limits; every key had a TTL and contained only hashed usernames).
- Migration `0557b33bd281` was upgraded, downgraded and re-upgraded on a throwaway local database.

**Production deployment (November 23, 2026):**

- The owner applied migration `0557b33bd281` on Supabase (`alembic_version` = `0557b33bd281`), set a new 32+ byte `JWT_SECRET_KEY` on Render, deployed the backend manually, and confirmed the live app works.
- Read-only checks against production (no logins, no rate-limited endpoints):
  - The deployed frontend bundle calls `rs-ppa-backend-v2.onrender.com`, includes `logout-all` and no longer sets `withCredentials`.
  - Backend responses carry `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and HSTS.
  - `GET /me` and `POST /logout` without a token return `401 {"error": "Please log in to continue."}` (the new uniform reply; the old backend had no `/logout`).
  - A CORS preflight from `https://rs-ppa.vercel.app` is allowed for the `Authorization` header, with no `Access-Control-Allow-Credentials`.

**Notes and remaining minor items:**

- **CI on the production branch:** the workflow triggers now include `perf/add-request-diagnostics` (and a manual "Run workflow" button). First green run: GitHub Actions run 45152442674 on `558f7b3`: backend `465 passed, 5 warnings`, frontend `201 passed` (14 suites), build compiled. Vercel deploys in parallel with CI, so CI cannot block the frontend deploy; deploy the backend on Render only after a green run.
- **`TRUSTED_PROXY_COUNT=3` in production.** Measured on Render on November 23, 2026 with the `PROXY_DIAGNOSTICS` log: every request arrives with three `X-Forwarded-For` entries appended by infrastructure (client IP, then a Cloudflare edge address `104.23.x.x`, then Render's internal load balancer `10.x.x.x`), and a local proxy inside the container connects to gunicorn from `127.0.0.1`. The client IP also matches `True-Client-IP` / `CF-Connecting-IP`. A request with a fake `X-Forwarded-For: 6.6.6.6` showed the fake value as a fourth entry on the far left, so **`TRUSTED_PROXY_COUNT=3`** is set in production. With 3, a shorter-than-expected chain falls back to `127.0.0.1` (the shared bucket) instead of trusting a client value. Residual risk: a client able to reach Render's load balancer without Cloudflare could fake one entry; the per-account login limit still applies. If Render changes its routing, re-measure. `PROXY_DIAGNOSTICS` was switched off again afterwards.
- Rate-limit behavior (429) has not been exercised in production (it is covered by tests and was checked against a local Redis). Now that clients have separate buckets, a test with a made-up username is safe if wanted.
- Branch-protection/required-check settings.

### Planned After Phase 3 — RAG and AI Integration

A separate project-document learning chatbot and the PPA Knowledge Copilot are planned after Phase 3 and before Phase 4. Earlier documents called this "Phase 3B"; it is now listed as the RAG/AI phase to avoid confusion with the security work above.

**Status: in progress, local development only (not committed or deployed).**

- Design: a separate async **FastAPI AI service** in `ai_service/`, with its own venv and requirements. Flask is unchanged.
- RAG answers questions about PPA and general financial education.
- Agent tools fetch the user's own data by calling Flask with the user's token. pandas computes the numbers.
- Groq generates the answers, with Gemini for embeddings and as fallback.
- [x] Step 1 (Nov 23, 2026): skeleton, local Postgres 17 + pgvector 0.8.1 in Docker (`127.0.0.1:5434`), `ai` schema, `/health/live` and `/health/ready`. 16 tests pass. Baseline: ~59 MB RAM, ~47.5 MB of packages.
- [x] Step 2 (Nov 23, 2026): 16 knowledge documents (PPA user guide + finance notes with sources), heading-aware chunking (94 chunks, about 8.4k tokens), Gemini embedding client, incremental ingestion, `ai.documents` / `ai.chunks` with HNSW and full-text indexes, hybrid retrieval (vector + keyword, RRF), 36-question evaluation set, own migration runner. Ingested with real Gemini embeddings (Nov 24): hybrid retrieval hit@5 1.00, hit@1 0.94, MRR 0.97 on 36 questions. A free-tier 429 on the first run led to a client-side rate limiter and single-batch ingestion. 77 tests pass.
- [x] Step 3 (Nov 24, 2026): `POST /v1/ask` and `GET /v1/usage`.
  - Auth through Flask `/me` (no JWT secret in the AI service; fails closed).
  - Groq `openai/gpt-oss-120b` with Gemini `gemini-3.5-flash-lite` fallback.
  - Deterministic advice and injection refusals, and a relevance gate (0.61, calibrated).
  - Citation verification; ungrounded answers are blocked.
  - Per-user daily and per-minute limits with atomic quota reservation.
  - Audit log that stores no question text, and a kill switch.
  - Live smoke test: 11 questions behaved as designed, about 7.2k tokens. 197 tests pass. About 64 MB RAM.
- [x] Step 3 follow-ups (Nov 24, 2026):
  - Checked real provider limits: Groq 1,000 requests/day and 8,000 tokens/minute (from its response headers); Gemini Flash Lite 15/minute, 500/day; Gemini embeddings 100/minute, 1,000/day (AI Studio).
  - Quota day now resets with Gemini (midnight Pacific), shown to users in IST (1:30 PM IST in winter). `/v1/usage` returns `resets_at`. Added `tzdata`.
  - 503s say how long to wait (busy for N seconds, or until the daily reset), using the providers' own retry information.
  - A request that fails because every provider is down no longer uses up the user's daily request.
  - Answers cut off at 700 tokens carry a notice; `finish_reason` is audited (migration `0003`).
  - Accepted and documented: Gemini is a single point of failure for search.
  - 216 tests pass (Flask's 468 unchanged). Overall write-up: `AI_AND_RAG.md`.
- [ ] Step 4: agent tools that call Flask, plus pandas analysis
- [x] Step 5: chat panel in React (CRA), end-to-end tests. Done on Nov 25, 2026 (AssistantChat, CORS, a real-login end-to-end test; frontend 217, AI service 271, Flask 480)
- [x] Fine-tuning phase (Nov 26, 2026): precise questions about the owner's transactions.
  - Flask `GET /transactions/query` replaced `/transactions/summary`. The model fills in a validated structured query, never SQL.
  - The AI tool `query_transactions` replaced two tools.
  - Chat history: the last 3 turns, not stored.
  - Money movement (transfers, card bills, investments) is kept out of spending totals, configured by `MONEY_MOVEMENT_CATEGORIES`.
  - Help mode points to "My data" when it finds nothing.
  - Tests: Flask 491, AI service 288, frontend 221 (223 after round 2: named things searched by name, follow-ups keep the previous search, double welcome fixed).
  - Rounds 3–4: `must_match` (AND search), and "the model picks rows by meaning, the code adds them up" (`add_up_transactions`) for small sets such as one trip. Tests: AI service 297, frontend 224.
  - Before deploying: set `MONEY_MOVEMENT_CATEGORIES` on Render.
  - Before deploying: `ASSISTANT_LIMITS_ENABLED` must be `true` (or unset); it is `false` locally only for testing (Nov 26).
  - Nov 27: code writes My-data answers (1 trip for simple questions, 2 for picks); Gemini takes any trip Groq fails; tokens per trip logged.
  - Before deploying: apply AI migration `0005_audit_trips` on Supabase.
  - Before deploying: `MONEY_MOVEMENT_CATEGORIES` on Render must include `repayment` (owner's change, Nov 27).
  - To do: savings transactions in the transaction query (deposit/withdrawal mapping).
  - Done (Nov 27): savings transactions in the transaction query; open question: should savings deposits count as income?
  - Nov 27: savings deposits left out of totals (owner's decision); the chat is on every signed-in page; three help-mode notes added (money basics, payments in India, PPA terms). The owner runs `python -m app.rag.ingest`; before deploying, ingest into Supabase too.
  - Nov 27: help-mode "Click here" links to the right page, form and account (action names from code, fixed destinations in the browser, live user-specific account picker).
  - Full test run before step 6 (Nov 27): Flask 497, AI service 385, frontend 244, all passing; frontend production build succeeds.
- [ ] Step 6: measure, then choose hosting
  - Nov 27: measured in a 512 MB / 0.1 CPU Linux container: 45 MB idle, 47 MB peak at about 99 requests/s, about 10 s startup, 261 MB image. Recommended: Render free web service (root `ai_service`) plus the Supabase `ai` schema with a restricted role. Watch: 750 free instance hours a month are shared by Flask and the AI service.
  - Nov 27: AI service deploys like Flask: `ai_service/Dockerfile` + `start.sh` apply AI migrations and sync help notes to Supabase on every deploy. One-time Supabase setup in `ai_service/db/supabase_setup.sql` (restricted login `ppa_ai_app`, owns only the `ai` schema). Rehearsed locally; the migration runner fix found there is in `app/migrate.py`. Exact steps: `ai_service/README.md`, "Deploying: Render (free) + Supabase".
  - Follow-up: the CI workflow does not run the AI service tests yet.
  - Done (Nov 27): CI job `ai-service` (parallel with the Flask/frontend job) runs the AI service tests against a `pgvector/pgvector:0.8.1-pg17` service container and builds the AI service Docker image. In CI, missing-database tests fail instead of skipping. `.claude/` is git-ignored. First CI run: 4 database tests failed (CI database had no `vector`/`ai`); fixed by running `db/init/001_extensions.sql` in the job.
  - Dec 9: the AI service now wakes up at login, not on the first question. The browser sends `POST /v1/wake` once a user is signed in (after login, or after a reload with a stored session). The endpoint needs the login token (401 without it, 503 if Flask cannot check it), reads no body, returns 204 with nothing, and does no model, database or quota work. The browser ignores every failure (no error shown, no logout). Tests: AI service 393, Flask 497, frontend 248, all passing. Production: redeploy the AI service on Render and the frontend on Vercel; no new environment variables or Supabase changes.

Root `pytest.ini` now has `testpaths = tests`, so Flask's test run does not collect the AI service tests. Details are in `ai_service/README.md`.

### Planned (not started): RAG transparency dashboard (noted December 3, 2026)

**Goal:** a dashboard that shows, for the question just asked, what happened inside the assistant and how close each decision was. It is for tuning the RAG: the chunk size, the relevance gate, the keyword weight, the prompts and the trips.

**Scope:**

- **Both modes:** Help mode (PPA help notes and finance notes) and My data mode.
- **Live view only:** it shows the metrics of the question being asked. Storing the metrics of every question is **not** required (the existing `ai.audit_log` already keeps per-question totals and `trips`).
- **Production or not:** decided after it is built. Until then it is a local and testing tool.

**Metrics to show:**

1. **Vector search, top 5:** each chunk's note and section, with its similarity score.
2. **Keyword search, top 5:** each chunk's note and section, with its keyword rank.
3. **Relevance gate (help mode):** the best similarity against the threshold (currently 0.61), and how close it was.
4. **Token and quota usage at each stage:**
   - the question's own quota (the per-user daily question count);
   - after the relevance gate, before the model call (whether a model call was needed, and the context about to be sent);
   - the model call's tokens (input, output), and what is left of the daily quotas.
5. **How many trips (model calls) happened**, with each trip's purpose and provider (Groq or Gemini fallback) and its tokens. My data mode already records these in `trips`.

6. **What was sent and what was dropped, readable, for both modes:** each chunk or data item as text, marked *sent* or *dropped*, with the limit that dropped it.
   - **Help mode:** top-K (`RAG_TOP_K`), and the context budget (`CONTEXT_MAX_TOKENS`, 1,800). `fit_to_budget` drops whole chunks from the bottom of the ranking; it never compresses or cuts text, and always keeps the best chunk.
   - **My data mode:** history cut-offs (3 turns; answers cut to 450 characters in the browser and 800 in the service), the 6 search words and 3 must-match entries, the 30-row cap, descriptions cut to 80 characters, columns removed when picking, and money-movement and savings exclusions.
7. **Estimated vs actual input tokens, per trip:** the application's breakdown (system prompt, tool menu, history, question, context or rows, each estimated at about 4 characters per token) next to Groq's or Gemini's reported input and output tokens, and the difference. Today only the context chunks are estimated, and only the provider's totals are recorded (`trips`).
8. **Controls:** which setting or code limit governs each cut, so it can be tuned from the dashboard's findings.

**Access and privacy (owner's decision, December 9, 2026):**

- The dashboard is behind the normal PPA login and shows **only the logged-in user's own questions and data**.
- The same rule applies locally and in production, if the owner decides to deploy it.
- My data details are personal, so they are never shown to anyone else or in a public view.

**Status:** an idea only; nothing is built yet. Build it only when the owner asks.

**Update, December 27, 2026: built; pushed December 29, not deployed yet.** It is the **AI Insights** page (`/insights`), backed by a new microservice, `insights_service/` (FastAPI, port 8002).

- All 8 metrics above are shown, for both modes, live (the page refreshes every 3 seconds). A **Usage** view adds totals per day, provider and purpose from `ai.audit_log`.
- Details are kept in memory only (20 questions per user, 4 hours); nothing new is stored in a database.
- Off unless configured, so production is unaffected.
- Tests: AI service 404, insights service 28, frontend 254. Live check: 2 model calls and 1 embedding, 2,828 Groq tokens.
- [ ] **Found with the page (not fixed):** after a question about a bank balance, "How much did I spend on food?" was searched in bank accounts only: ₹830 instead of ₹1,470 (test user). The model carried "bank" over from the earlier turn, and the written answer does not say the search was limited to bank accounts.
  - Fixed the same day: code drops the limit unless the question or the search being followed up names that kind of account, and a limited answer now says so ("bank accounts only"). Live re-check: the model made the same mistake and the code corrected it to ₹1,470. AI service tests: 411.
- **Owner's decision (December 27):** past question text is not saved. The page is for observing AI usage and showing interviewers how it is tracked and tuned.
- **Groq cut its free tier** to 100 requests a day and 10 a minute (it was 1,000 and 30). Effects: `AI_AND_RAG.md`, "Groq's lower free limits".
- [ ] The chat panel's "% left" counts only tokens, so it can show plenty left after Groq's 100 requests are used. Decide whether to count requests too.
  - Done (December 27): with the per-user caps off, the panel shows whichever of Groq's daily tokens or requests is closer to running out. Tests: AI service 412, frontend 254.
- **Vague questions in My data (December 28; pushed December 29, not deployed yet).** Found with the page: "online ordering food, Jan to Feb 2026" gave ₹13,420.50 (every food row) instead of ₹3,875.75 (Zomato and Swiggy). Now the model reads the user's own transaction names and picks the ones that fit; code adds them up. Details: `AI_AND_RAG.md`, "Vague questions: look first, then decide".
- **Docker PPA brought up to date, demo data added (January 1, 2027).** Docker was at the first of four migrations, with no Redis, AI service or Insights. Compose now runs all seven services. The old Docker data was kept. Help-note vectors were copied from the local AI database, so no Gemini calls were used.
  - `scripts/demo_data.sql`: 207 made-up transactions over six months for one demo user, for interviews. Running it again moves the dates up to today. It refuses a user with accounts it did not create.
  - Checked: 90 run dates between January 2027 and February 2028, the app's own billing gives the same card totals, and every page in the browser. The AI assistant was not asked anything in Docker.
  - AI Insights and the December 28 fixes are deployed (reported by the owner, January 1, 2027).
- **AI Insights made ready to deploy (pushed December 29, not deployed yet).** Render's free services sleep, so: the browser wakes the insights service at login, the AI service waits up to 90 seconds to hand over a trace, and the page stops checking on logout or after 5 idle minutes. CI now tests `insights_service/`. Steps: `insights_service/README.md`, "Deploying".
  - Tests: frontend 258, AI service 438, insights service 28, Flask 523 (Flask unchanged since that run).
  - The repo is public, so most real rupee amounts in the docs were replaced with made-up ones that still add up.
- **Help could not answer "How to add money to a bank?" (December 28; pushed December 29, not deployed yet).** The right section ranked 7th and only 5 are sent. Fixed in the notes, not by raising the limit: two short sections in `02-banks.md` (adding money, taking money out). Details: `AI_AND_RAG.md`, "A help question that ranked too low". Help test set: 50 questions, the right section or note is in the top 5 for all. AI service tests: 437.
  - Test questions with known answers: `ai_service/eval/my_data_set.json` (15 questions, made-up data). Free run: 15 of 15. Live runs with the real model used 11 Groq calls on 4 questions (online food, all food, cabs, medical). Two failed at first and led to fixes; all 4 were right the last time they were asked.
  - Tests: Flask 500, AI service 430.
  - [ ] Ask the user when a question is unclear ("all food, or only app orders?"): agreed as the next step, not built.
  - [ ] When a list is cut, say so in the answer ("30 of 52 rows listed"): suggested, not built.
  - [ ] The local PostgreSQL session runs in India time, but the app stores UTC times. Locally, a second card transaction on the same day can be refused ("must be on or after the last transaction's date"), and evening entries can count for the next day. Check that production's session is UTC (`SHOW timezone;`).
- [ ] Decide whether to deploy it.

### Optional, after the metrics dashboard: context compression (noted December 9, 2026)

**When:** only **after** the RAG transparency dashboard is built, and only **if** it shows answers are inaccurate because of token limits or dropped context. This is completely optional, not a commitment.

**Lossless options (the same information in fewer tokens; try these first):**

1. **Compact row format:** name the columns once and send each row as values only, with shorter dates (no repeated year). Already half done: columns are listed once.
2. **Remove words every row shares:** e.g. when the search is "goa", say "all rows are from the Goa trip" once and send "31st bf", "petrol 1st jan" instead of "goa trip …" on every row. Often saves 20–30% of row text.
3. **Send only the fields the model needs.** Already done when picking (no account column, and no type column when the search fixes it).
4. **Send fixed text only when it's needed.** Already done: the pick rules come only with a list to pick from, and later trips get only the tool they need.
5. **Short codes for repeated values:** e.g. "A = HDFC Regalia" once, then "A" on each row. Helps only when values repeat a lot.
6. **Prompt caching (provider-side):** the identical start of each request (rules plus tool menu) may be cached by the provider. It doesn't shrink what the model reads; whether it helps on Groq's free tier needs checking. (Set aside earlier.)

With 1, 2 and 5 together, a 30-row pick list could plausibly shrink by about a third.

**Lossy options (bigger savings, with risk of losing something; only with testing against known answers):**

7. **Code decides the obvious rows first:** rows with "petrol", "cab" or "parking" are counted as travel by code, and only unclear rows go to the model. Fewer tokens, and it could get past the 30-row pick cap. Risk: code rules can be wrong.
8. **Group near-identical rows:** e.g. "water ×3 (₹80, ₹110, ₹80)" as one line. Small risk that rows that look alike don't belong together.
9. **Help mode: summarise long notes, or send only the relevant sentences of a chunk.** Risk: a sentence that seemed irrelevant was the answer. Writing concise notes is the safer lever.
10. **Compression by a smaller AI model** (e.g. LLMLingua). Not recommended for finance data: it can drop the very word or number that mattered.

**Guiding rules:**

- Totals, counts and averages are always computed by SQL over all rows, so compression must never touch the numbers.
- Choose options from the dashboard's per-trip token breakdown (rows, rules, tool menu or history, whichever is biggest).
- Re-check against known answers (e.g. Goa travel ₹2,350, Shree gifts ₹4,698.53, Zomato ₹16,143.29) after any change.

### Remaining Roadmap

After the above work: Docker integrated into CI, automated deployment, production security/configuration, reliability, logging and monitoring, system design, and optional advanced engineering.

---

## Completed

### Application Foundation

* [x] Flask Backend
* [x] React Frontend
* [x] PostgreSQL Integration
* [x] JWT Authentication
* [x] SQLAlchemy ORM
* [x] Flask-Migrate
* [x] React Routing / Components
* [x] Financial modules
* [x] Dashboard

### Deployment

* [x] Vercel Frontend Deployment (auto-deploys on push)
* [x] Render Backend Deployment (manual deploys only)
* [x] Supabase PostgreSQL
* [x] Render Key Value (Redis) for the dashboard cache

All hosting must stay on free tiers.

### Docker

* [x] Docker Fundamentals
* [x] Backend Dockerization
* [x] Frontend Dockerization
* [x] PostgreSQL Container
* [x] Docker Volumes
* [x] Docker Networking
* [x] Docker Compose
* [x] Local Docker environment validation

### Git / GitHub

* [x] Separate working branches
* [x] Repository cleanup for generated files and local environments
* [x] Environment/secrets protection
* [x] Reviewed staged changes before commits
* [x] Pull Requests
* [x] PR review / secret review
* [x] Merged PR workflow
* [x] Safe local main synchronization
* [x] Clean working tree verification
* [x] `.gitattributes` for shell scripts

### GitHub Actions CI

* [x] Pull Request CI
* [x] Main branch CI
* [x] Ubuntu runner, PostgreSQL 17 service
* [x] Python 3.12 setup and backend dependency installation
* [x] Backend Python validation
* [x] Backend pytest execution (`pytest -q`)
* [x] Node 22 setup and `npm ci`
* [x] Frontend Jest tests (`npm test -- --watchAll=false`) — added in Phase 3
* [x] CI triggers include the production branch `perf/add-request-diagnostics`, plus `workflow_dispatch`
* [x] First green run on the production branch (GitHub Actions run 45152442674 on `558f7b3`: backend `465 passed, 5 warnings`, frontend `201 passed` (14 suites), build compiled)
* [x] React production build validation
* [x] CI-only JWT key of sufficient length (32+ bytes)
* [x] CI failure/recovery exercise

---

## Phase 3A — Backend Regression

### Modules Covered

* [x] Authentication / Registration / Login / `/me`
* [x] User API and deletion rules
* [x] Banks (including cursor pagination, filters and query-count checks)
* [x] Savings
* [x] Assets
* [x] Transaction exports / backup
* [x] Credit Cards
* [x] Dashboard and dashboard Redis cache
* [x] Rate limiting (`tests/test_rate_limiting.py`)
* [x] Token lifecycle (`tests/test_token_lifecycle.py`)
* [x] API-wide hardening (`tests/test_api_hardening.py`)

### Defect Found and Fixed — Credit-Card Billing Summary

`POST /credit_cards/<id>/process_billing` did not return `transactions_billed` or `total_amount_billed`, although the credit-card page displays both in its billing-details panel. The backend now returns them, computed before payments are re-applied. Existing billing calculations were not changed. `tests/test_credit_cards.py` asserts the new fields for the empty and the mixed-transactions cases.

### Bank Transaction History

`tests/test_banks.py` covers cursor pagination and filter-scope mismatch, malformed cursors, stable continuation when newer rows are inserted, combined filters across pages, legacy page-number compatibility, IST date boundaries, amount bands, search contract, invalid filters and authorization.

The query-count test now expects **three** SELECT statements on the cursor path, not two: the first one is the per-request token revocation check added in Phase 3B. The test still proves there is no `COUNT(*)` on the cursor path.

### Credit-Card Timestamp Note

Credit-card transaction datetime/timezone behavior is sensitive across local and Render environments. The testing work intentionally did not refactor the existing timestamp conversion/order logic. The five remaining test warnings (`datetime.utcnow()` deprecation) are left for the same reason.

### Backend Regression History

| Date | Result | Notes |
|---|---|---|
| Earlier notes | `389 passed`, then `411 passed`, 5 warnings | Historical |
| Nov 22, 2026 | `414 passed`, 5 warnings | Phase 3A baseline |
| Nov 23, 2026 | `465 passed`, 5 warnings | After rate limiting, token lifecycle and hardening tests |

Do not change financial calculations or timestamp behavior merely to make a test pass. First determine whether the test setup or expectation is incorrect, or whether the application has a genuine defect.

---

## Phase 3B — Auth and API Security

Audit findings (November 22, 2026) that started this work: no rate limiting, no forwarded-header handling, no request-size limit, no logout/revocation (tokens stayed valid for their full one-day lifetime), exception text returned in 500 replies, and CORS advertising credentials that the app does not use.

### Tampered and simultaneous requests (December 28, 2026; pushed December 29, not deployed yet)

Checked by sending requests the app's pages never send. Another user's accounts, exports and profile were refused; edited tokens were refused; client-sent balances were ignored. Three gaps were found and fixed, all limited to the sender's own account:

* [x] Banks and cards saved `NaN` as a balance, limit or amount (`app/utils/input_checks.py`, `number()`)
* [x] Simultaneous requests all read the old balance: 5 of 8 withdrawals of the same 5,000 were accepted. Bank, savings and asset routes that change a balance, or delete an account, now lock the row (`with_for_update`); cards already did
* [x] A description over 200 characters or a category over 50 gave a 500; now a 400 that says the limit
* [x] Tests: `tests/test_tampered_requests.py` (23; 22 failed before the fix)
* [ ] Account names over 100 characters still give a 500
* [ ] Bank, savings, card and asset names are unique across all users, not per user: two users cannot both have "HDFC", and the error reveals the name is taken (needs a migration)
* [ ] After deploying, check production for old `NaN` values: `SELECT id FROM bank WHERE balance = 'NaN';` (the local database has none)

### Rate Limiting (Flask-Limiter)

* [x] `/login` per client IP: `10 per minute;50 per hour` (every attempt counts)
* [x] `/login` per account: `5 per 15 minutes`, counting only failed (401) attempts; key is a SHA-256 digest of the username
* [x] `/register` per client IP: `3 per hour`
* [x] Profile password change: `5 per 15 minutes` wrong current-password attempts per account
* [x] Limits are checked before the view runs, so blocked requests never reach password hashing (about 0.4 s of CPU each)
* [x] Moving-window strategy; counters in the existing Redis under `ppa:ratelimit`, every key with a TTL
* [x] Falls back to per-process memory with the same limits if Redis is unreachable; Redis errors never turn a normal reply into a 500
* [x] JSON 429 with a readable wait time and `retry_after`
* [x] `ProxyFix` trusts exactly `TRUSTED_PROXY_COUNT` proxies, so clients cannot choose their own bucket with a fake `X-Forwarded-For`
* [x] Unknown usernames are checked against a dummy hash, so response time does not reveal which usernames exist

All limits can be changed through environment variables (see `config.py`).

### JWT Lifecycle

* [x] `POST /logout` revokes the current token (its `jti` is stored in the new `revoked_token` table)
* [x] `POST /logout-all` increments `user.token_version`, which invalidates every token issued earlier (`ver` claim)
* [x] Changing the password requires `current_password`, ends all other sessions, and returns a fresh token for the current device
* [x] Tokens of deleted accounts are rejected
* [x] Every token problem (expired, revoked, invalid signature, malformed, missing) returns **401** with `{"error": ...}`. Flask-JWT-Extended's default 422 for invalid tokens left the frontend stuck with a dead token.
* [x] Tokens issued before this change have no `ver` claim and are treated as version 0, so deploying does not log anyone out
* [x] One combined query per authenticated request checks both the version and the revocation list
* [x] Revocation state lives in PostgreSQL, not Redis: the Redis instance is a disposable `allkeys-lru` cache, and an evicted revocation would silently re-enable a logged-out token
* [x] Startup warning when `JWT_SECRET_KEY` is shorter than 32 bytes
* [ ] Refresh tokens / shorter access-token lifetime — deferred (Step 2)
* [ ] Moving the token out of `localStorage` — deferred; depends on the refresh-token design

Migration: `migrations/versions/0557b33bd281_add_token_revocation.py` (additive: `user.token_version` with default 0, new `revoked_token` table and index). It must be applied **before** the new backend is deployed. The old backend keeps working against the upgraded schema.

Frontend: the Profile dialog has a "Current Password" field, a hint that changing the password logs out other devices, and a "Log out of all devices" button. Logout now also revokes the token on the server (without blocking the UI if that call fails).

### API Hardening

* [x] `MAX_CONTENT_LENGTH` (default 256 KB, `MAX_REQUEST_KB`) with a JSON 413
* [x] 15 handlers that returned `str(e)` in 500 replies now use `server_error()`: generic message to the client, full traceback in the server log
* [x] Unhandled exceptions return a generic JSON 500
* [x] Route-coverage test: every route except `/`, `/login`, `/register` and static files must return 401 without a token
* [x] Dead commented-out code removed from `app/routes.py` (old unauthenticated `/transfers` and other endpoints that were not live), plus the unused `createTransfer` frontend helper
* [x] CORS: `supports_credentials` disabled and `withCredentials` removed from the frontend (the token is sent in a header, not a cookie)
* [x] API security headers: `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Strict-Transport-Security`
* [ ] Frontend security headers / CSP on Vercel — deferred (no `vercel.json` yet; a wrong CSP can break the live site)

### Dependency Updates

* [x] Python: Flask 3.1.3, Werkzeug 3.1.9, Jinja2 3.1.6, Mako 1.3.12, python-dotenv 1.2.2, PyJWT 2.15.0, pypdf 6.21.4, Flask-Cors 6.0.0, Pillow 13.0.0; Flask-Limiter 4.1.1 added. `pip-audit`: no known vulnerabilities.
* [x] Frontend: axios 1.21.1, react-router-dom 7.18.6. No package that ships to the browser is flagged by `npm audit`.
* [ ] 64 remaining `npm audit` advisories are in Create React App build tooling only; fixing them means migrating off CRA (for example to Vite), which is a separate task.

---

## Phase 3C — Frontend Automated Tests

* [x] Missing `@testing-library/jest-dom` dependency added, plus `@testing-library/dom` and `@testing-library/user-event`
* [x] `setupTests.js` polyfills for jsdom (`TextEncoder`, `matchMedia`, `ResizeObserver`) and `localStorage` cleanup after each test
* [x] Jest `moduleNameMapper` entries so axios and react-router v7 load under CRA's Jest
* [x] Starter `App.test.js` replaced with routing/auth tests
* [x] Pages: Login, Dashboard, Banks, Savings, Assets, Credit Cards
* [x] Components: Modal, DataTable, delete confirmation, transaction table, Profile dialog
* [x] Services: `api.js` (token handling, 401 logout, session helpers) and backend status
* [x] Accessibility fix found by the tests: each `Modal` now gets a unique title id (`useId`) instead of a shared `modal-title`

Result: `201 passed` in 14 suites (local, November 23, 2026).

---

## Phase 3 Completion Criteria

- [x] Meaningful backend coverage gaps reviewed and addressed
- [x] Backend automated tests pass locally (`465 passed`)
- [x] Frontend automated testing established (`201 passed`)
- [x] Frontend test setup reproducible from committed dependency files (once committed)
- [x] Workflow defines backend tests, frontend tests and the React build
- [x] Targeted auth/API security hardening with regression tests
- [x] Documentation updated
- [x] Changes reviewed, committed and pushed (`306bdb8` on `perf/add-request-diagnostics`)
- [x] Production configuration and deployment completed (see checklist below)
- [x] CI triggers cover the production branch
- [x] A CI run on the production branch passes
- [x] `TRUSTED_PROXY_COUNT` measured and set (3)
- [ ] Required-check / branch-protection settings (optional for a single-developer repo)

---

## Deployment Checklist for This Change Set

**Completed on November 23, 2026** (`TRUSTED_PROXY_COUNT` was set to 3 later the same day, after measuring). Kept as the reference order for future backend/frontend changes. Order matters because the frontend auto-deploys on push and the backend is deployed manually.

1. **Generate a strong JWT key** (32+ random bytes), e.g. `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Set it as `JWT_SECRET_KEY` on Render and in the local `.env`. Changing it logs every user out once; they now get a clean 401 and the login page.
2. **Set `TRUSTED_PROXY_COUNT` on Render** to the real number of proxies that append to `X-Forwarded-For` (check the header first). `0` makes everyone share the proxy's IP bucket; too high lets clients spoof their IP.
3. **Check Render Key Value**: eviction policy and memory headroom (rate-limit counters share it with the dashboard cache).
4. **Apply migration `0557b33bd281` to Supabase** (`flask db upgrade`) before deploying the backend. It is additive and safe for the currently running backend.
5. **Push** (Vercel deploys the frontend). The new frontend no longer sends credentials and works with both the old and the new backend. Pushing first matters: the old frontend still requests credentials, which the new backend no longer allows.
6. **Deploy the backend manually on Render.**
7. **Verify in production:** login, a wrong password, logout, logout-all, password change, dashboard `X-Dashboard-Cache`, and that a 429 appears after repeated failed logins.
8. **Confirm the GitHub Actions run** for the pushed branch is green.

Optional cleanup: delete the leftover `~*` folders in `venv\Lib\site-packages` from the pip upgrade (Windows locked them; they are harmless).

---

## Future Phases

### RAG and AI Integration (after Phase 3)

**Status (November 24, 2026): in progress, local only. Steps 1–3 done; see "Planned After Phase 3 — RAG and AI Integration" above and `AI_AND_RAG.md`.** The original plan below is kept for reference.

**Update (later on November 24, 2026): step 4 done.**

- **"My data" mode:** five read-only tools over Flask's GET endpoints, called with the user's token.
  - Groq only; Python computes; a number check.
  - At most 3 tool calls; the figures are returned with every answer.
- **AI-service logging:** structured logs, request id, allowlist and redaction, a Groq quota warning, and an audit report.
- **Tests:** 269 (AI service), 468 (Flask).

**Update (November 25, 2026):** new Flask endpoint `GET /transactions/summary` (`app/transactions/transaction_summary.py`).

- PostgreSQL computes totals by type, category, India-time month and account, plus the largest 5, for the logged-in user's bank and card transactions.
- The AI tool uses it instead of paging through rows, so totals cover thousands of transactions; measured at 26 ms for 5,000 rows.
- 12 new Flask tests.
- No migration needed.

**Original status: Planned. Not implemented.**

The goal is to develop two related projects:

1. A separate project-document learning chatbot for understanding RAG concepts.
2. PPA Finance Copilot, initially grounded in approved documentation and trusted financial-education material.

Planned work:

- [ ] Learn document ingestion, extraction, chunking, metadata and embeddings.
- [ ] Evaluate PostgreSQL `pgvector` and PostgreSQL full-text search.
- [ ] Implement retrieval, context construction and grounded answer generation.
- [ ] Return source references and handle insufficient evidence.
- [ ] Integrate the Knowledge Copilot into the React frontend and Flask backend.
- [ ] Create a repeatable evaluation dataset and automated tests.
- [ ] Add model credentials, usage controls and appropriate error handling.
- [ ] Document the RAG architecture and its data flows.

Personalized financial analysis is a later extension. The backend must calculate exact financial values and enforce authorization. Private financial-data tools must not be enabled until the required Phase 6 security controls are in place.

---

### Phase 4 — Docker Integrated into CI

* [ ] Build backend Docker image in CI
* [ ] Build frontend Docker image in CI
* [ ] Verify Docker image builds successfully

### Phase 5 — Continuous Deployment

* [ ] Automated Render deployment
* [ ] Deployment triggers
* [ ] Deployment secrets
* [ ] Deployment failure handling
* [ ] Rollback strategy

### Phase 6 — Production Configuration & Security

* [ ] Separate Local / Docker / CI / Production configuration model
* [ ] Review secrets management
* [ ] Review production environment variables
* [x] Initial API security hardening (Phase 3B: rate limiting, token revocation, request limits, CORS, error replies, headers)
* [ ] Refresh tokens and token storage
* [ ] Frontend CSP / security headers on Vercel
* [ ] Migrate off Create React App build tooling

### Phase 7 — Production Reliability

* [ ] Health endpoint
* [ ] Deployment health checks
* [ ] Migration-aware deployment flow
* [ ] Rollback handling

### Phase 8 — Logging & Monitoring

* [ ] Application logs
* [x] Server-side logging of unexpected 500 errors (details no longer sent to clients)
* [x] AI service only (local, Nov 24, 2026): structured application logs with request ids, an allowlist of fields and redaction; a Groq quota warning; an audit-table report (`python -m app.report`)
* [ ] Database error visibility
* [ ] Health monitoring
* [ ] Alerts

### Phase 9 — System Design & Scalability

- [ ] Document architecture and trade-offs
- [ ] Scalability analysis
- [x] Add opt-in request and SQL cursor-execution diagnostics for performance investigation
- [x] Implement optional Redis cache-aside for dashboard summary, spending and asset-allocation responses
- [x] Add per-user generation-based cache invalidation hooks after successful domain writes
- [x] Deploy Redis alongside the production backend on Render and configure it through `REDIS_URL`
- [ ] Verify cache behavior and invalidation reliability against the production Redis instance
- [ ] Verify migration and trigram-index usage with realistic query plans
- [ ] Compare local/development and production timings under comparable conditions
- [ ] Evaluate background job execution where a concrete workload requires it

### Phase 10 — Advanced / Optional Engineering

- [x] Redis — dashboard cache and rate-limit counters
- [ ] Background jobs
- [x] Caching — dashboard cache-aside with TTL and per-user generation invalidation
- [x] Rate limiting — login, registration and password change (Phase 3B)
- [ ] API versioning
- [ ] Advanced authentication (refresh tokens, MFA)
- [ ] Performance testing
- [ ] Load testing
- [ ] Infrastructure as Code

Only add these when they solve a real engineering problem.

---

## Current Position

```text
Full-stack application                 ✅
Docker foundation                      ✅
Git / GitHub workflow                  ✅
GitHub Actions CI foundation           ✅

Phase 3 — Testing + Auth/API Security  ✅ COMPLETE (Nov 23, 2026)
    3A Backend regression              ✅ 465 passed (local)
    3B Rate limiting                   ✅ Verified with local Redis
    3B JWT logout / revocation         ✅ Migration checked locally
    3B API hardening + dependencies    ✅
    3C Frontend tests                  ✅ 201 passed (local)
    3D CI workflow + docs              ✅ Updated
    Commit / push                      ✅ 306bdb8
    Production config + deploy         ✅ Nov 23, 2026
    CI triggers for production branch  ✅ 558f7b3
    First green CI run                 ✅ 465 + 201 passed
    TRUSTED_PROXY_COUNT                ✅ 3 (measured on Render)

RAG & AI Integration                   🟡 IN PROGRESS (local only, nothing committed)
    Step 1 Foundation                  ✅ Nov 23
    Step 2 Knowledge base + retrieval  ✅ hit@5 1.00, MRR 0.97
    Step 3 Grounded answers API        ✅ Nov 24, 216 tests
    Step 4 Agent tools (own data)      ✅ Nov 24, "My data" mode + logging, 269 tests
    Step 5 Chat panel + E2E            ✅ Nov 25, real-login E2E passed
    Fine-tuning (precise questions)    ✅ Nov 26, structured queries + chat history
    Step 6 Hosting decision            ← NEXT
Phase 4 — Docker in CI                 ⏳
Phase 5 — Automated deployment         ⏳
Phase 6 — Security / configuration     🟡 Started (Phase 3B)
Phase 7 — Reliability                  ⏳
Phase 8 — Logging / monitoring         🟡 Started (AI service logging, local)
Phase 9 — System design / scalability  🟡 IN PROGRESS
Phase 10 — Advanced engineering        🟡 PARTIALLY COMPLETE
```

Phase 3 is complete. Deferred security items (refresh tokens, token storage, frontend CSP, leaving Create React App) are tracked under Phase 6. The RAG and AI Integration phase is in progress locally (see `AI_AND_RAG.md`).
