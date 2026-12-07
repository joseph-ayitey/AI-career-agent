"""Draft answers to screening questions for the application pack (spec F5).

Sensitive questions (work authorisation, salary, legal declarations, health, diversity)
are detected in code and never reach the LLM: they are listed as "answer yourself".
Drafted answers go through the same claim rules as documents; an answer that cannot be
traced to verified facts is dropped and the question is left for the candidate.
"""

import uuid

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.llm import LLMClient, LLMOutputError
from app.llm.providers import LLMNotConfiguredError, LLMRefusalError, LLMUnavailableError
from app.llm.tags import wrap
from app.models import Application, Job, ScreeningAnswer, User
from app.sensitive import sensitive_question_category
from app.services.account import verified_facts
from app.services.claim_check import check_sentences, split_sentences
from app.services.matching import job_payload
from app.services.profile_data import fact_payload

PROMPT_ID = "screening.answer"
PROMPT_VERSION = 1

COMMON_QUESTIONS = {
    "en": [
        "Why are you interested in this role?",
        "Describe your most relevant experience for this role.",
        "What are your main strengths for this position?",
        "Tell us about an achievement you are proud of.",
        "Are you legally authorised to work in this country?",
        "What are your salary expectations?",
    ],
    "es": [
        "¿Por qué te interesa este puesto?",
        "Describe tu experiencia más relevante para este puesto.",
        "¿Cuáles son tus principales fortalezas para este puesto?",
        "Cuéntanos un logro del que te sientas orgulloso u orgullosa.",
        "¿Tienes permiso de trabajo en este país?",
        "¿Cuáles son tus pretensiones salariales?",
    ],
    "ca": [
        "Per què t'interessa aquest lloc?",
        "Descriu la teva experiència més rellevant per a aquest lloc.",
        "Quins són els teus punts forts per a aquest lloc?",
        "Explica'ns un èxit del qual estiguis orgullós o orgullosa.",
        "Tens permís de treball en aquest país?",
        "Quines són les teves pretensions salarials?",
    ],
}

SYSTEM_PROMPT = """You draft answers to job application screening questions for a job \
seeker, using only their verified profile facts (each with an id) and the job listing.

- Answer each question in 2 to 4 sentences, in first person, in the language given in \
<answer_language>.
- Use only what the facts state. No invented experience, numbers or dates. Cite the ids \
of the facts each answer uses in fact_ids.
- If the facts do not give enough to answer honestly (for example notice period, \
availability, or preferences the profile does not cover), set can_answer to false and \
leave answer empty. The candidate will answer it.
- Never mention nationality, immigration or work authorisation, salary, health, age or \
family, even if asked."""


class DraftedAnswer(BaseModel):
    n: int
    can_answer: bool
    answer: str = ""
    fact_ids: list[str] = Field(default_factory=list)


class DraftedAnswers(BaseModel):
    answers: list[DraftedAnswer]


def add_questions(db: Session, app_row: Application, questions: list[str]) -> list[ScreeningAnswer]:
    start = len(
        db.scalars(
            select(ScreeningAnswer.id).where(ScreeningAnswer.application_id == app_row.id)
        ).all()
    )
    rows = []
    for i, q in enumerate(questions):
        q = q.strip()[:1000]
        if not q:
            continue
        category = sensitive_question_category(q)
        row = ScreeningAnswer(
            application_id=app_row.id,
            question=q,
            sensitive_category=category,
            state="sensitive" if category else "pending",
            position=start + i,
        )
        db.add(row)
        rows.append(row)
    db.commit()
    return rows


def ensure_common_questions(db: Session, app_row: Application, lang: str) -> None:
    has_any = db.scalar(
        select(ScreeningAnswer.id).where(ScreeningAnswer.application_id == app_row.id).limit(1)
    )
    if not has_any:
        add_questions(db, app_row, COMMON_QUESTIONS.get(lang, COMMON_QUESTIONS["en"]))


def run_drafting(db: Session, llm: LLMClient, application_id: uuid.UUID, lang: str) -> None:
    app_row = db.get(Application, application_id)
    if app_row is None:
        return
    user = db.get(User, app_row.user_id)
    job = db.get(Job, app_row.job_id)
    # Sensitive questions are filtered out here, before anything is sent to the LLM.
    pending = db.scalars(
        select(ScreeningAnswer).where(
            ScreeningAnswer.application_id == application_id,
            ScreeningAnswer.state == "pending",
            ScreeningAnswer.sensitive_category.is_(None),
        )
    ).all()
    if not pending:
        return
    facts = verified_facts(db, user)
    if not facts:
        for row in pending:
            row.state = "no_facts"
        db.commit()
        return
    try:
        response = llm.complete(
            db,
            prompt_id=PROMPT_ID,
            prompt_version=PROMPT_VERSION,
            model=get_settings().llm_model_screening_answers,
            system=SYSTEM_PROMPT,
            user_message="\n\n".join(
                [
                    wrap("answer_language", lang),
                    wrap("candidate_facts", fact_payload(facts)),
                    wrap("job", job_payload(job)),
                    wrap(
                        "questions",
                        [{"n": i, "question": r.question} for i, r in enumerate(pending)],
                    ),
                ]
            ),
            user_id=user.id,
            schema=DraftedAnswers,
            max_tokens=6000,
        )
        by_n = {a.n: a for a in response.parsed.answers}
        drafts = [(row, by_n.get(i)) for i, row in enumerate(pending)]
        # Independent claim check on every drafted sentence.
        sentences, owners = [], []
        for row, draft in drafts:
            if draft and draft.can_answer and draft.answer.strip():
                for s in split_sentences(draft.answer):
                    sentences.append(s)
                    owners.append(row.id)
        verdicts = check_sentences(db, llm, sentences, facts, user.id)
        ok: dict[int, bool] = {}
        ids: dict[int, list[str]] = {}
        for owner, (status, fact_ids, _reason) in zip(owners, verdicts, strict=True):
            ok[owner] = ok.get(owner, True) and status == "supported"
            ids.setdefault(owner, []).extend(fact_ids)
        for row, draft in drafts:
            if draft and draft.can_answer and ok.get(row.id):
                row.answer = draft.answer.strip()
                row.fact_ids = list(dict.fromkeys(ids[row.id]))
                row.state = "drafted"
            else:
                row.answer, row.fact_ids, row.state = None, [], "no_facts"
        db.commit()
    except (LLMOutputError, LLMRefusalError, LLMNotConfiguredError, LLMUnavailableError):
        db.rollback()
        for row in db.scalars(
            select(ScreeningAnswer).where(
                ScreeningAnswer.application_id == application_id, ScreeningAnswer.state == "pending"
            )
        ):
            row.state = "failed"
        db.commit()
