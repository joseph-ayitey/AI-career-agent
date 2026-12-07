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
| 2. Verified profile (F1) | Built; waiting for the real-model CV check and a timed tester review |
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

## Testing CV extraction (milestone 2)

`backend/sample_cvs/` holds 20 synthetic CVs (10 English, 10 Spanish; PDF and Word; plain,
table and long layouts; some mention work permits or nationality on purpose). Every person in
them is invented. Never add a real CV to the repo. Rebuild them with
`docker compose run --rm api python scripts/make_sample_cvs.py`.

```bash
# Check that all 20 files open and give text (free, no API calls)
docker compose run --rm api python scripts/eval_cv_extraction.py --text-only

# Full check with the real model (needs ANTHROPIC_API_KEY; costs a little)
docker compose run --rm api python scripts/eval_cv_extraction.py
```

The full check passes a CV when the model returns valid output, every expected job title and
language is found, and nothing about work authorisation, nationality or ID numbers is kept. It
prints the total cost. Milestone 2 also needs a tester to verify a profile in under 15 minutes.

## Languages

The interface is in English, Spanish and Catalan (`frontend/src/lib/messages.ts`). The build
fails if a translation is missing. The language follows the account once signed in, otherwise
the browser. The Spanish and Catalan text has not yet been reviewed by native speakers.

## AI models

Every LLM call uses Claude through `app.llm.LLMClient`. Each task has its own model setting, so one
can be changed without touching the others. All start on **Claude Opus 5.5** (`claude-opus-5-5`).

| Task | Setting | Feature |
| --- | --- | --- |
| CV extraction | `LLM_MODEL_CV_EXTRACTION` | F1 (in use) |
| Job parsing (manual add) | `LLM_MODEL_JOB_PARSING` | F2 |
| Match scoring | `LLM_MODEL_MATCH_SCORING` | F3 |
| Tailored CV and cover letter | `LLM_MODEL_DOCUMENT_WRITING` | F4 |
| Claim check | `LLM_MODEL_CLAIM_CHECK` | F4 |
| Screening answers | `LLM_MODEL_SCREENING_ANSWERS` | F5 |
| Email sorting | `LLM_MODEL_EMAIL_CLASSIFICATION` | F7 |
| Reply drafts | `LLM_MODEL_EMAIL_REPLY` | F7 |

To use the real model locally, set `LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY` in `.env`
(key from https://platform.claude.com), then `docker compose up -d`. Prices for cost logging are in
`backend/app/llm/pricing.json`.

**Demo mode (no API key).** Set `LLM_PROVIDER=demo` in `.env` and run
`docker compose up -d --force-recreate api worker`. Every CV upload then gives the same invented
example profile (organisations marked "(demo)"), so the upload, review and confirm screens can be
tested end to end. Nothing is sent to an AI service and nothing is billed. The CV and profile
screens show a yellow banner while it is on. Only CV reading is covered; never use it in
production. `LLM_PROVIDER=fake` is for the automated tests only.

## Decisions still open

- **Embeddings for matching (F3).** Claude has no embeddings model, so the cheap first stage of
  scoring needs a separate embeddings provider. Decide before milestone 3.
- **Terms and privacy notice.** The text does not exist yet; `TERMS_VERSION` is a draft marker.
- **Rate limiting on login and signup** before anything is exposed beyond localhost.
