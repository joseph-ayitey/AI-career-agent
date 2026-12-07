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
| 3. Discovery and matching (F2, F3) | Built; tested in demo mode and against live public job boards |
| 4. Documents and screening answers (F4, F5) | Built; tested in demo mode |
| 5. Tracker (F6) | Built |
| 6. Gmail (F7) | Built; tested with the demo inbox. Real Gmail needs a Google OAuth client |
| 7. Real-app basics: email verification, password reset, sign-in limits, approve-and-send, phone layout | Built; tested locally with Mailpit and the demo inbox |

Not yet checked with the real model: job parsing, match scoring, document writing, the claim
check, screening answers and email sorting. Run the eval scripts below once an API key is set.

## Run it locally

You need Docker Desktop and Node.js 20+. Python runs inside Docker, so your local Python
version does not matter.

```bash
# 1. Configure (first time only)
cp .env.example .env
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # paste into JWT_SECRET in .env

# 2. Start Postgres, Redis, local S3, the API, the worker and the scheduler (beat)
docker compose up -d --build

# 3. Start the web app
cd frontend && npm install && npm run dev
```

Then open http://localhost:3000. The API docs are at http://localhost:8000/docs.

| Service | URL | Notes |
| --- | --- | --- |
| Web app | http://localhost:3000 | Proxies `/api/*` to the API |
| Mailpit | http://localhost:8025 | Catches verification and password reset emails |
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
    routers/           HTTP endpoints (auth, account, profile, jobs, applications, gmail)
    services/          business logic: matching, documents, claim check, screening,
                       tracker, Gmail, budget, account export and deletion
    jobs/              job discovery: one adapter per source, normalising, de-duplication
    llm/               the one door for every LLM call (plus demo mode responders)
    embeddings.py      local hashing embedder for the cheap first matching stage
    crypto.py          encrypts Gmail tokens with GMAIL_TOKEN_KEY
    storage.py         S3 storage, files kept under users/<id>/
    audit.py           audit log helper
    worker.py          Celery tasks and the beat schedule
  alembic/             database migrations
  eval/                labelled test sets for the claim check and email sorting
  scripts/             admin and evaluation scripts (see below)
  tests/               pytest suite, runs against a separate test database
frontend/              Next.js web app
infra/db-init/         creates the test database on first Postgres start
.github/workflows/     CI (runs once the repo is on GitHub)
```

## Rules for contributors

These come from the MVP spec and are not optional:

1. **No fabrication.** Generated documents may only contain facts the candidate verified.
2. **The candidate decides.** Nothing is ever sent automatically. An email (a reply or an
   application by email) goes out only after the candidate reads the final text, ticks the
   confirmation and presses Send, and it goes out from their own mailbox.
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

## What the MVP does (milestones 3 to 6)

Try it all without an API key in demo mode (below). The flow:

1. **Jobs** (`/jobs`). Jobs come from public job boards: Greenhouse, Lever and Ashby company
   boards, and Adzuna once its keys are set. Sources are checked on a schedule by `beat`.
   *Find matches now* filters jobs by your preferences, ranks them cheaply, then scores the top
   ones in detail. Every score lists each requirement as met, partly met or missing, with the
   profile facts behind it. A missing essential requirement caps the score. Give feedback or
   hide jobs. *Add a job you found yourself* accepts pasted text, or a Greenhouse, Lever or
   Ashby link; other links are never fetched.
2. **Application pack** (`/applications/<id>`). Writes a tailored CV and cover letter from
   verified facts only. A separate check reads every sentence; anything it cannot trace to a
   fact, any number that is not in the facts, and any mention of work authorisation or
   nationality is highlighted and blocks export until edited or removed. Export gives PDF and
   Word. Screening answers are drafted for common and pasted questions; sensitive questions are
   never sent to the model.
3. **Tracker** (`/tracker`). Saved, preparing, applied, response, interview, offer, rejected,
   withdrawn. Every change is dated. Warns before applying twice to the same job.
4. **Inbox** (`/inbox`). Read-only Gmail access, after a separate consent. Only emails that
   mention a tracked company or recruiting words are stored, and only sender, subject and a
   short preview. Emails are sorted, linked to applications, can suggest a tracker update, and
   get reply drafts to copy. Disconnecting, or withdrawing the consent, deletes them and
   revokes the token. The demo inbox invents emails from your own tracked applications.

Contact details for documents are set under Preferences. They are never used for matching.

### Admin and evaluation scripts

Run inside the API container: `docker compose exec api python scripts/<name>.py`.

| Script | What it does |
| --- | --- |
| `job_sources.py list\|add\|enable\|disable\|run` | Manage job sources; see the top of the file for examples |
| `cost_report.py` | LLM spend by task and month, from the call log |
| `eval_claim_check.py` | Plants fabrications in documents and checks the claim check catches them |
| `eval_email_classification.py` | Sorting accuracy on 24 invented, labelled emails |
| `new_gmail_key.py` | Prints a new `GMAIL_TOKEN_KEY` |

In demo mode the claim check caught 11 of 11 planted fabrications with no false alarms, and
email sorting got 19 of 24 right. These numbers are for the rule-based demo only; run the
scripts again with the real model.

### Optional services

- **Adzuna**: set `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` (free at developer.adzuna.com).
- **Gmail**: create a Google OAuth client (web application) with the scope
  `gmail.readonly` and the redirect URI `http://localhost:3000/api/gmail/callback`. Set
  `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `GMAIL_TOKEN_KEY`. Until then only the demo
  inbox is offered.
- **Monthly budget**: `MONTHLY_BUDGET_USD` pauses detailed match scoring once reached.
- **Sending from Gmail**: `GMAIL_ALLOW_SEND=true`, and add the `gmail.send` scope to the
  Google OAuth client. People who connected before must reconnect to allow sending.

## Accounts and approve-and-send (milestone 7)

- **Email verification.** A link is sent at signup; a banner reminds people until they
  confirm. Links are single use, and only a hash is stored.
- **Password reset** by email (link valid for one hour), and **change password** under
  Account. Either one signs out every other session.
- **Sign-in limits.** Login, signup and reset requests are rate limited (Redis). Too many
  attempts give a "please wait" message.
- **Approve-and-send.** In the inbox, a reply draft can be reviewed, edited and sent. When a
  job advert gives an address ("send your CV to ..."), the application pack offers *Apply by
  email* with the exported CV and cover letter attached. Rules:
  - nothing is sent without ticking "I have read this email" and pressing Send;
  - placeholders like `[your available days]` must be filled first;
  - only exported documents (which passed the claim check) can be attached;
  - at most `OUTBOX_DAILY_LIMIT` emails per user per day (default 20);
  - the application moves to "applied" when its email is sent.
  In the demo inbox nothing leaves the app. With real Gmail it needs `GMAIL_ALLOW_SEND=true`,
  which also asks Google for the `gmail.send` permission.
- **Phone layout** for every screen.

Locally, system emails go to Mailpit (http://localhost:8025). Before going online, set
`SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD` and `MAIL_FROM` for a real email service. In
production the app refuses to start sending without them.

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
screens show a yellow banner while it is on. Every AI task has a rule-based stand-in: job
reading, match scoring, document writing, the claim check, screening answers, email sorting and
reply drafts. A demo job board and the demo inbox are switched on too. The results show how the
app works, not how good the real model is. Never use it in production. `LLM_PROVIDER=fake` is for the automated tests only.

## Decisions still open

- **Embeddings for matching (F3).** Claude has no embeddings model. For now the cheap first
  stage uses a local hashing embedder (no external service, no cost, works across the three
  languages only through shared words). Decide whether a real embeddings provider is worth it
  once real usage shows how good the ranking is.
- **InfoJobs.** Its API needs a partner agreement, so it is not connected.
- **Gmail verification.** Google requires an app review before the `gmail.readonly` and
  `gmail.send` scopes can be used by people outside the test-user list.
- **Outlook.** Not connected yet; Microsoft Graph would cover Outlook and Hotmail users.
- **Email service for production.** Which SMTP provider sends verification and reset emails.
- **Terms and privacy notice.** The text does not exist yet; `TERMS_VERSION` is a draft marker.
- **Rate limiting on login and signup** before anything is exposed beyond localhost.
