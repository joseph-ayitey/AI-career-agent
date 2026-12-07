"""Match scoring with reasons (spec F3). Runs in the worker.

Two stages to keep cost down:
1. Cheap filter: hard preferences (location, work mode, contract, language, salary floor)
   and embedding similarity between profile and job. No LLM. Drops most jobs.
2. LLM assessment for the top few only: score, requirements met and missing, deal-breakers.

Rules enforced in code, not only in the prompt:
- a missing essential requirement (or any deal-breaker) caps the score;
- a requirement marked "met" must cite a verified fact, or it is downgraded to "partial";
- requirements are ordered so essential gaps come first.
"""

import logging
import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.embeddings import get_embedder, strip_accents
from app.jobs.ingest import visible_jobs_filter, visible_to
from app.llm import LLMClient, LLMOutputError
from app.llm.providers import LLMNotConfiguredError, LLMRefusalError, LLMUnavailableError
from app.llm.tags import wrap
from app.models import Application, Job, Match, Preferences, ProfileFact, User
from app.services.budget import budget_exhausted
from app.services.profile_data import (
    fact_payload,
    load_profile,
    preferences_payload,
    profile_text,
    profile_version,
)

log = logging.getLogger(__name__)

PROMPT_ID = "match.score"
PROMPT_VERSION = 1

SYSTEM_PROMPT = """You assess how well one job fits one job seeker, for a careers assistant \
used by people looking for work in Spain, many of them newcomers rebuilding a career.

You get the candidate's verified profile facts (each with an id), their job preferences, \
and the job listing. Work only from these. Never assume skills or experience that no fact \
states.

Do this:
1. List the job's requirements (skills, experience, qualifications, languages, licences). \
Mark a requirement essential when the listing says it is required, essential, a must, \
"imprescindible", "obligatorio", or sets a minimum (years, level, licence). Nice-to-haves \
are not essential.
2. For each requirement decide: "met" (a fact clearly shows it), "partial" (related \
evidence, or less than asked), or "missing" (no fact supports it). For met and partial, \
cite the ids of the facts that show it in fact_ids. Use only ids from the list.
3. Deal-breakers: hard conflicts with the candidate's stated preferences (for example the \
job is onsite in another city and they only want remote). Do not invent others.
4. Score 0-100 for overall fit: 85+ strong fit, 65-84 good fit with small gaps, 40-64 \
partial fit, below 40 weak fit. A missing essential requirement means at most 40.
5. summary: one or two plain sentences, speaking to the candidate as "you".

Never use or mention nationality, immigration or work authorisation, age, gender, health, \
religion or ethnicity, and never guess them. Write explanations and the summary in the \
language given in <reply_language>. Keep each explanation under 25 words."""


class AssessedRequirement(BaseModel):
    requirement: str
    essential: bool = False
    status: Literal["met", "partial", "missing"]
    explanation: str = ""
    fact_ids: list[str] = Field(default_factory=list)


class MatchAssessment(BaseModel):
    score: int = Field(ge=0, le=100)
    summary: str
    requirements: list[AssessedRequirement] = Field(default_factory=list)
    deal_breakers: list[str] = Field(default_factory=list)


# --- Stage 1: cheap filter ----------------------------------------------------------

_LANGUAGE_NAMES = {
    "en": {"en", "english", "ingles", "angles"},
    "es": {"es", "spanish", "espanol", "castellano", "castella", "espanyol"},
    "ca": {"ca", "catalan", "catala"},
}


def language_codes(names: list[str]) -> set[str]:
    codes = set()
    for name in names:
        cleaned = strip_accents(name.lower()).strip()
        for code, aliases in _LANGUAGE_NAMES.items():
            if cleaned in aliases or cleaned.split(" ")[0] in aliases:
                codes.add(code)
    return codes


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", strip_accents(text.lower())).strip()


def drop_reason(job: Job, prefs: Preferences | None, languages: set[str]) -> str | None:
    """Why a job fails the candidate's hard preferences, or None if it passes."""
    if prefs is not None:
        if prefs.work_modes and job.work_mode and job.work_mode not in prefs.work_modes:
            return "work_mode"
        if prefs.locations and job.location and job.work_mode != "remote":
            where = _norm(job.location)
            wanted = [_norm(loc) for loc in prefs.locations]
            if not any(w and (w in where or where in w) for w in wanted):
                return "location"
        if (
            prefs.contract_types
            and job.contract_type
            and job.contract_type not in prefs.contract_types
        ):
            return "contract"
        if (
            prefs.min_salary
            and job.salary_max
            and job.salary_currency in (None, prefs.salary_currency)
            and job.salary_max < prefs.min_salary
        ):
            return "salary"
    if languages and job.language and job.language not in languages:
        return "language"
    return None


# --- Stage 2: LLM assessment --------------------------------------------------------


def apply_rules(assessment: MatchAssessment, known_ids: set[str]) -> dict:
    cap = get_settings().match_essential_cap
    reqs = []
    for r in assessment.requirements:
        ids = [i for i in r.fact_ids if i in known_ids]
        status = r.status
        if status == "met" and not ids:
            status = "partial"  # a "met" with no cited fact is not proven
        reqs.append(
            {
                "requirement": r.requirement[:300],
                "essential": r.essential,
                "status": status,
                "explanation": r.explanation[:400],
                "fact_ids": ids,
            }
        )
    order = {"missing": 0, "partial": 1, "met": 2}
    reqs.sort(key=lambda r: (order[r["status"]], not r["essential"]))
    essential_missing = any(r["essential"] and r["status"] == "missing" for r in reqs)
    score = assessment.score
    if essential_missing or assessment.deal_breakers:
        score = min(score, cap)
    return {
        "score": score,
        "summary": assessment.summary[:600],
        "requirements": reqs,
        "deal_breakers": [d[:300] for d in assessment.deal_breakers],
        "essential_missing": essential_missing,
    }


def job_payload(job: Job) -> dict:
    return {
        "title": job.title,
        "company": job.company,
        "location": job.location,
        "work_mode": job.work_mode,
        "contract_type": job.contract_type,
        "description": job.description[:8000],
    }


def assess(
    db: Session,
    llm: LLMClient,
    user: User,
    job: Job,
    facts: list[ProfileFact],
    prefs: Preferences | None,
    match: Match,
    version: str,
) -> Decimal | None:
    settings = get_settings()
    response = llm.complete(
        db,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        model=settings.llm_model_match_scoring,
        system=SYSTEM_PROMPT,
        user_message="\n\n".join(
            [
                wrap("reply_language", user.language),
                wrap("candidate_facts", fact_payload(facts)),
                wrap("preferences", preferences_payload(prefs)),
                wrap("job", job_payload(job)),
            ]
        ),
        user_id=user.id,
        schema=MatchAssessment,
        max_tokens=4000,
    )
    result = apply_rules(response.parsed, {str(f.id) for f in facts})
    for key, value in result.items():
        setattr(match, key, value)
    match.profile_version = version
    match.scored_at = datetime.now(UTC)
    db.commit()
    return response.cost_usd


def run_matching(db: Session, llm: LLMClient, user: User, *, only_job_id=None) -> dict:
    """Refresh one candidate's matches. Returns counts for the audit log and the screen."""
    settings = get_settings()
    facts, prefs = load_profile(db, user)
    if not facts:
        result = {"status": "no_verified_facts"}
        audit.record(db, "match.run", user_id=user.id, details=result)
        db.commit()
        return result
    version = profile_version(facts, prefs)
    languages = language_codes(
        (prefs.work_languages if prefs else [])
        + [f.title for f in facts if f.fact_type == "language"]
    )
    vector = get_embedder().embed([profile_text(facts, prefs)])[0]

    distance = Job.embedding.cosine_distance(vector)
    rows = db.execute(
        select(Job, distance).where(*visible_jobs_filter(), visible_to(user.id))
    ).all()
    applied_jobs = set(db.scalars(select(Application.job_id).where(Application.user_id == user.id)))

    kept: list[tuple[Job, float]] = []
    dropped = 0
    for job, dist in rows:
        similarity = 1.0 - float(dist) if dist is not None else 0.0
        mine = job.owner_user_id == user.id or job.id in applied_jobs
        if not mine and drop_reason(job, prefs, languages):
            dropped += 1
            continue
        kept.append((job, similarity))

    mine_first = sorted(
        kept,
        key=lambda js: (js[0].owner_user_id != user.id and js[0].id not in applied_jobs, -js[1]),
    )
    keep = mine_first[: settings.match_keep_top]
    keep_ids = {job.id for job, _ in keep}

    existing = {m.job_id: m for m in db.scalars(select(Match).where(Match.user_id == user.id))}
    # Unassessed matches that fell out of the shortlist are removed; assessed ones stay.
    stale = [m.id for jid, m in existing.items() if jid not in keep_ids and m.score is None]
    if stale:
        db.execute(delete(Match).where(Match.id.in_(stale)))
    for job, similarity in keep:
        match = existing.get(job.id)
        if match is None:
            match = Match(user_id=user.id, job_id=job.id)
            db.add(match)
            existing[job.id] = match
        match.similarity = round(similarity, 4)
    db.commit()

    to_assess = [
        (job, existing[job.id])
        for job, _ in keep
        if not existing[job.id].dismissed
        and (existing[job.id].score is None or existing[job.id].profile_version != version)
        and (only_job_id is None or job.id == only_job_id)
    ][: settings.match_llm_top_n]

    assessed, failed, total_cost = 0, 0, Decimal(0)
    stopped = None
    if to_assess and budget_exhausted(db):
        stopped = "budget_exceeded"
        to_assess = []
    for job, match in to_assess:
        try:
            cost = assess(db, llm, user, job, facts, prefs, match, version)
            total_cost += cost or Decimal(0)
            assessed += 1
        except (LLMOutputError, LLMRefusalError):
            db.rollback()
            failed += 1
        except (LLMNotConfiguredError, LLMUnavailableError) as exc:
            db.rollback()
            stopped = (
                "llm_not_configured"
                if isinstance(exc, LLMNotConfiguredError)
                else "llm_unavailable"
            )
            break

    result = {
        "status": "done" if stopped is None else stopped,
        "candidates": len(rows),
        "dropped_by_filter": dropped,
        "shortlisted": len(keep),
        "assessed": assessed,
        "failed": failed,
        "cost_usd": str(total_cost),
    }
    audit.record(db, "match.run", user_id=user.id, details=result)
    db.commit()
    return result
