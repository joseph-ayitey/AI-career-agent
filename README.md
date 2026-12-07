# AI Career Agent

An assistant that helps job seekers apply to fewer, better-matched jobs with better documents.
The MVP runs in **Assisted Mode**: the agent finds, ranks, prepares and tracks; the candidate
decides and submits. Nothing is sent on the candidate's behalf.

The full MVP specification (scope, features, data model, build plan, guardrails) lives in the
shared doc "AI Career Agent: MVP Specification".

## Status

| Milestone | State |
| --- | --- |
| 1. Foundations: auth, consent, account deletion, audit log, storage, LLM wrapper | Done |
| 2. Verified profile (F1) | Next |
| 3. Discovery and matching (F2, F3) | |
| 4. Documents (F4, F5) | |
| 5. Tracker (F6) | |
| 6. Gmail (F7) | |

## Run it locally

You need Docker Desktop and Node.js 20+. Python runs inside Docker, so your local Python
version does not matter.

```bash
# 1. Configure (first time only)
cp .env.example .env
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # paste into JWT_SECRET in .env

# 2. Start Postgres, Redis, local S3, the API and the worker
docker compose up -d --build

# 3. Start the web app
cd frontend && npm install && npm run dev
```

Then open http://localhost:3000. The API docs are at http://localhost:8000/docs.

| Service | URL | Notes |
| --- | --- | --- |
| Web app | http://localhost:3000 | Proxies `/api/*` to the API |
| API | http://localhost:8000 | FastAPI, migrations run on start |
| Postgres | localhost:5432 | user/password `career`, with pgvector |
| Redis | localhost:6379 | Celery broker |
| S3 (SeaweedFS) | localhost:8333 | Local only, no auth |

All ports are bound to `127.0.0.1`, so they are not reachable from your network.

## Everyday commands

```bash
# Backend tests and lint (inside the API container)
docker compose run --rm api pytest
docker compose run --rm api ruff check . && docker compose run --rm api ruff format --check .

# New database migration after changing app/models.py
docker compose run --rm api alembic revision --autogenerate -m "describe the change"
docker compose run --rm api alembic upgrade head   # also runs automatically on API start

# Frontend
cd frontend && npm run lint && npm run build

# Logs, stop, reset everything (deletes local data)
docker compose logs -f api worker
docker compose down
docker compose down -v
```

## Project layout

```
backend/
  app/
    main.py            FastAPI app
    config.py          settings from environment
    models.py          database tables
    routers/           HTTP endpoints (auth, account)
    services/          business logic (account export and deletion)
    llm/               the one door for every LLM call
    storage.py         S3 storage, files kept under users/<id>/
    audit.py           audit log helper
    worker.py          Celery app (background workers)
  alembic/             database migrations
  tests/               pytest suite, runs against a separate test database
frontend/              Next.js web app
infra/db-init/         creates the test database on first Postgres start
.github/workflows/     CI (runs once the repo is on GitHub)
```

## Rules for contributors

These come from the MVP spec and are not optional:

1. **No fabrication.** Generated documents may only contain facts the candidate verified.
2. **The candidate submits.** Nothing in the MVP sends applications or emails.
3. **Legal sources only.** No scraping of LinkedIn, Indeed or Glassdoor; no CAPTCHA bypassing.
4. **Sensitive questions stay manual.** Never draft answers on work authorisation, immigration
   status, salary commitments, legal declarations, health or diversity.
5. **Least data.** Never log CV text, email bodies or other personal content. Audit `details`
   hold ids and short labels only.
6. **Every LLM call goes through `app.llm.LLMClient`**, with a prompt id and version.

## Decisions still open

- **LLM provider.** The wrapper uses a `fake` provider for now. Adding a real one is one class in
  `backend/app/llm/providers.py`. Prices go in a JSON file (see `pricing.example.json`), never in code.
- **Terms and privacy notice.** The text does not exist yet; `TERMS_VERSION` is a draft marker.
- **Rate limiting on login and signup** before anything is exposed beyond localhost.
