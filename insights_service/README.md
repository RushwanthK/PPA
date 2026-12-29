# PPA Insights Service

A small service behind the **AI Insights** page. It shows a signed-in user what the AI assistant did with **their own** questions: search results, the relevance gate, what was sent or dropped, every model call, and tokens. Built December 27, 2026. **Local only for now.**

## Stack

Python 3.12, FastAPI, uvicorn, Pydantic, httpx (the same pinned versions as `ai_service`), pytest. The page is React with Recharts, inside `portfolio-app`. No database, no AI key, no new frontend package.

## How it fits

```text
Browser ──ask──► AI service :8001 ──answer──► Browser
                     │ after answering, in the background
                     ▼  POST /internal/traces   (X-Service-Key)
              Insights service :8002   (memory only, per user)
                     ▲  GET /v1/traces, /v1/traces/{id}, /v1/usage   (PPA login)
Browser (/insights) ─┘
                     └─ /v1/usage asks the AI service's GET /v1/usage/history with the user's login
```

If this service is down, the assistant answers as usual and only the trace is lost.

## Endpoints

| Method | Path | Who | Purpose |
|---|---|---|---|
| `POST` | `/internal/traces` | AI service (service key) | Receives one finished trace; 1 MB at most |
| `GET` | `/v1/traces` | PPA login | The user's recent questions, newest first |
| `GET` | `/v1/traces/{request_id}` | PPA login | One question in full; 404 for anyone else's |
| `DELETE` | `/v1/traces` | PPA login | Forget the user's traces |
| `GET` | `/v1/usage?days=14` | PPA login | Totals per day, provider and purpose |
| `GET` | `/health/live` | anyone | The process is up |

## Privacy and security

- Traces contain questions, answers and rows of personal data, so they stay **in memory**: 20 per user, 4 hours, gone on restart. They are never logged or written to disk.
- Every read is checked with Flask's `/me` and filtered by that user's id. If Flask is down, nobody gets in.
- Only the AI service can add traces, using a shared key of at least 32 characters. Without a key, all traces are refused.
- Traces never contain API keys, the login token or headers.
- Usage history comes from `ai.audit_log`: counts and labels, no text.

## Run locally

Setup, once, from `insights_service/`:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
```

Settings (already done on the owner's machine):

- `insights_service/.env`: `INSIGHTS_SERVICE_KEY` (see `.env.example`)
- `ai_service/.env`: `INSIGHTS_URL=http://127.0.0.1:8002` and the same `INSIGHTS_SERVICE_KEY`
- `portfolio-app/.env.development`: `REACT_APP_INSIGHTS_API_URL=http://localhost:8002`

Start, next to Flask, the AI service and the web app:

```powershell
.venv\Scripts\python -m uvicorn app.main:create_app --factory --port 8002 --no-access-log
```

Tests: `.venv\Scripts\python -m pytest`

**To turn it off:** remove the two settings from `ai_service/.env` (no trace is collected) and the one from `.env.development` (the page and menu entry disappear). Production has none of them, so it is off there.

## Deploying (Render free + Vercel)

Planned December 29, 2026; not deployed yet. The page is part of the Vercel site. The service needs one running process for its memory, so it goes on Render. Supabase needs nothing. Deploy in this order:

1. **Flask on Render:** deploy the latest commit. It goes first because the AI service uses its new `names` option.
2. **New Render web service:** Language Python 3, Root Directory `insights_service`, Instance type Free, Health Check Path `/health/live`, Auto-Deploy off.
   - Build: `pip install -r requirements.txt`
   - Start: `uvicorn app.main:create_app --factory --host 0.0.0.0 --port $PORT --no-access-log`

   | Variable | Value |
   |---|---|
   | `PYTHON_VERSION` | `3.12.6` |
   | `INSIGHTS_SERVICE_KEY` | a new key, not the local one: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
   | `FLASK_API_URL` | the Flask service URL |
   | `AI_API_URL` | the AI service URL |
   | `INSIGHTS_CORS_ORIGINS` | the Vercel site URL |
   | `INSIGHTS_MAX_USERS` | `10` (limits memory use) |

3. **AI service on Render:** add `INSIGHTS_URL` (this service's URL) and the same `INSIGHTS_SERVICE_KEY`, then deploy the latest commit. The log says "AI Insights traces are on".
4. **Vercel:** add `REACT_APP_INSIGHTS_API_URL` (this service's URL) and redeploy. Never put the key in Vercel: `REACT_APP_*` values are visible in the browser.

**Sleeping services.** Render's free services sleep after 15 minutes without requests, take about a minute to wake, and share 750 hours a month.

- The browser wakes this service at login (`GET /health/live`, no login token sent).
- The AI service waits up to 90 seconds when it sends a trace, in the background, so a trace is not lost and the answer is not delayed.
- The page checks for new questions every 3 seconds, which keeps this service and Flask awake. It stops on logout, on leaving the page, while its browser tab is hidden, and after 5 minutes without activity.
- When this service sleeps, its question details are gone. Usage totals stay, because they are in Supabase.

## Limits to know

- Questions rejected by the per-minute or daily limit stop before a trace starts, so they are not shown.
- Token estimates count 4 characters per token. JSON (the tool menu) really takes fewer, so My data estimates run high.
- Traces live in one process. Several instances would need a shared store such as Redis.
