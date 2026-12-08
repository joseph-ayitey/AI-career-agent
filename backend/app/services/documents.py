"""Tailored CV and cover letter (spec F4). Runs in the worker.

The writer (LLM) chooses which verified facts matter for the job and writes the summary,
role bullets and letter paragraphs, citing facts for every sentence. Everything that can
be printed straight from a fact (job titles, employers, dates, education, skills,
languages, certificates) is built by code from the fact itself, so it cannot drift.
Then the claim check runs (services/claim_check.py).
"""

import logging
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.llm import LLMClient, LLMOutputError
from app.llm.providers import LLMNotConfiguredError, LLMRefusalError, LLMUnavailableError
from app.llm.tags import wrap
from app.models import (
    Application,
    ContactDetails,
    Document,
    DocumentKind,
    DocumentStatus,
    Job,
    ProfileFact,
    User,
)
from app.services.account import verified_facts
from app.services.claim_check import check_document
from app.services.matching import job_payload
from app.services.profile_data import fact_payload

log = logging.getLogger(__name__)

PROMPT_ID = "document.write"
PROMPT_VERSION = 1

SYSTEM_PROMPT = """You write a tailored CV and cover letter for a job seeker applying to \
one job. You get their verified profile facts (each with an id) and the job listing.

The one rule that matters most: write nothing that the facts do not support. No invented \
skills, tools, duties, results, numbers or dates; no inflating ("helped with" must not \
become "led"). Every sentence you write must cite, in fact_ids, the ids of the facts it \
is based on. A separate checker will reject any sentence it cannot trace to those facts, \
so a shorter honest document is better than a longer one.

CV:
- summary: 2 or 3 sentences presenting the candidate for this job, from the facts.
- roles: choose the roles relevant to the job (most recent first, at most 5). For each, \
2 to 4 bullets rewording the role's description and achievements to show what this job \
asks for. A bullet may only use the role itself and its own achievements.
- education_ids, certification_ids, skill_ids, language_ids: the facts to list, most \
relevant first. Skills: at most 12.

Cover letter: 3 or 4 short paragraphs, each a list of sentences with fact_ids. Open with \
why this role fits their experience, give 2 or 3 concrete examples from the facts that \
match the job's requirements, and close by saying they would welcome a conversation, \
tied to a fact (for example their most relevant role). No greeting or sign-off: the app \
adds those. Do not mention salary, nationality, immigration or work authorisation, age, \
health or family.

Write in the language given in <document_language>. Keep a warm, direct, professional \
tone; no clichés like "I am a passionate team player"."""


class Sentence(BaseModel):
    text: str
    fact_ids: list[str] = Field(default_factory=list)


class RoleSection(BaseModel):
    role_id: str
    bullets: list[Sentence] = Field(default_factory=list)


class CvDraft(BaseModel):
    summary: list[Sentence] = Field(default_factory=list)
    roles: list[RoleSection] = Field(default_factory=list)
    education_ids: list[str] = Field(default_factory=list)
    certification_ids: list[str] = Field(default_factory=list)
    skill_ids: list[str] = Field(default_factory=list)
    language_ids: list[str] = Field(default_factory=list)


class LetterParagraph(BaseModel):
    sentences: list[Sentence] = Field(default_factory=list)


class DocumentDraft(BaseModel):
    cv: CvDraft
    letter: list[LetterParagraph] = Field(default_factory=list)


LABELS = {
    "en": {
        "profile": "Profile",
        "experience": "Experience",
        "education": "Education",
        "skills": "Skills",
        "languages": "Languages",
        "certifications": "Certifications",
        "present": "present",
        "dear": "Dear {company} hiring team,",
        "closing": "Kind regards,",
    },
    "es": {
        "profile": "Perfil",
        "experience": "Experiencia",
        "education": "Formación",
        "skills": "Competencias",
        "languages": "Idiomas",
        "certifications": "Certificaciones",
        "present": "actualidad",
        "dear": "Estimado equipo de selección de {company}:",
        "closing": "Un saludo cordial,",
    },
    "ca": {
        "profile": "Perfil",
        "experience": "Experiència",
        "education": "Formació",
        "skills": "Competències",
        "languages": "Idiomes",
        "certifications": "Certificacions",
        "present": "actualitat",
        "dear": "Benvolgut equip de selecció de {company}:",
        "closing": "Salutacions cordials,",
    },
}


def fmt_date(value: str | None) -> str:
    """European style: "2022-03" -> "03/2022"."""
    if not value:
        return ""
    if len(value) == 7:
        return f"{value[5:]}/{value[:4]}"
    return value


def date_range(f: ProfileFact, lang: str) -> str:
    start = fmt_date(f.start_date)
    end = LABELS[lang]["present"] if f.is_current else fmt_date(f.end_date)
    if start and end:
        return f"{start} – {end}"
    return start or end


def block(kind: str, text: str, *, checked: bool, source: str = "writer", fact_ids=None) -> dict:
    return {
        "kind": kind,
        "text": text.strip(),
        "checked": checked,
        "source": source,
        "fact_ids": list(fact_ids or []),
    }


def header_blocks(contact: ContactDetails | None) -> list[dict]:
    if contact is None or not contact.full_name:
        return []
    lines = [block("name", contact.full_name, checked=False, source="contact")]
    bits = [b for b in (contact.city, contact.phone, contact.email, *(contact.links or [])) if b]
    if bits:
        lines.append(block("line", " · ".join(bits), checked=False, source="contact"))
    return lines


def _fact_line(f: ProfileFact, lang: str) -> str:
    parts = [f.title]
    if f.organisation:
        parts.append(f.organisation)
    text = ", ".join(parts)
    dates = date_range(f, lang)
    return f"{text} · {dates}" if dates else text


def build_cv_blocks(
    draft: CvDraft, facts: list[ProfileFact], contact: ContactDetails | None, lang: str
) -> list[dict]:
    by_id = {str(f.id): f for f in facts}
    labels = LABELS[lang]

    def pick(ids: list[str], fact_type: str) -> list[ProfileFact]:
        seen, out = set(), []
        for i in ids:
            f = by_id.get(i)
            if f is not None and f.fact_type == fact_type and i not in seen:
                seen.add(i)
                out.append(f)
        return out

    blocks = header_blocks(contact)
    if draft.summary:
        blocks.append(block("heading", labels["profile"], checked=False, source="label"))
        text = " ".join(s.text.strip() for s in draft.summary if s.text.strip())
        ids = [i for s in draft.summary for i in s.fact_ids]
        blocks.append(block("paragraph", text, checked=True, fact_ids=ids))

    # Every confirmed role is listed, newest first, so the work history has no unexplained
    # gaps. The writer only adds bullets, to the roles it chose as relevant.
    sections: dict[str, list] = {}
    for r in draft.roles:
        sections.setdefault(r.role_id, []).extend(r.bullets)
    roles = sorted(
        (f for f in facts if f.fact_type == "role"),
        key=lambda f: (f.end_date is None, f.end_date or f.start_date or "", f.start_date or ""),
        reverse=True,
    )
    if roles:
        blocks.append(block("heading", labels["experience"], checked=False, source="label"))
        for f in roles:
            blocks.append(
                block(
                    "role", _fact_line(f, lang), checked=True, source="fact", fact_ids=[str(f.id)]
                )
            )
            for b in sections.get(str(f.id), []):
                if b.text.strip():
                    blocks.append(block("bullet", b.text, checked=True, fact_ids=b.fact_ids))

    for key, fact_type, ids in (
        ("education", "education", draft.education_ids),
        ("certifications", "certification", draft.certification_ids),
    ):
        chosen = pick(ids, fact_type)
        if chosen:
            blocks.append(block("heading", labels[key], checked=False, source="label"))
            for f in chosen:
                blocks.append(
                    block(
                        "line",
                        _fact_line(f, lang),
                        checked=True,
                        source="fact",
                        fact_ids=[str(f.id)],
                    )
                )

    skills = pick(draft.skill_ids, "skill")[:12]
    if skills:
        blocks.append(block("heading", labels["skills"], checked=False, source="label"))
        blocks.append(
            block(
                "line",
                ", ".join(f.title for f in skills),
                checked=True,
                source="fact",
                fact_ids=[str(f.id) for f in skills],
            )
        )
    languages = pick(draft.language_ids, "language")
    if languages:
        blocks.append(block("heading", labels["languages"], checked=False, source="label"))
        blocks.append(
            block(
                "line",
                ", ".join(f"{f.title} ({f.level})" if f.level else f.title for f in languages),
                checked=True,
                source="fact",
                fact_ids=[str(f.id) for f in languages],
            )
        )
    return blocks


def build_letter_blocks(
    paragraphs: list[LetterParagraph], job: Job, contact: ContactDetails | None, lang: str
) -> list[dict]:
    labels = LABELS[lang]
    blocks = header_blocks(contact)
    blocks.append(
        block(
            "line",
            datetime.now(ZoneInfo(get_settings().app_timezone)).strftime("%d/%m/%Y"),
            checked=False,
            source="label",
        )
    )
    blocks.append(
        block("line", labels["dear"].format(company=job.company), checked=False, source="label")
    )
    for p in paragraphs:
        text = " ".join(s.text.strip() for s in p.sentences if s.text.strip())
        if text:
            ids = [i for s in p.sentences for i in s.fact_ids]
            blocks.append(block("paragraph", text, checked=True, fact_ids=ids))
    blocks.append(block("line", labels["closing"], checked=False, source="label"))
    if contact and contact.full_name:
        blocks.append(block("line", contact.full_name, checked=False, source="contact"))
    return blocks


def document_language(job: Job, user: User, requested: str | None) -> str:
    for lang in (requested, job.language, user.language):
        if lang in LABELS:
            return lang
    return "en"


def next_version(db: Session, application_id: uuid.UUID, kind: str) -> int:
    current = db.scalar(
        select(func.max(Document.version)).where(
            Document.application_id == application_id, Document.kind == kind
        )
    )
    return (current or 0) + 1


def start_generation(db: Session, app_row: Application, language: str | None) -> list[Document]:
    """Create the two document rows in "generating" state; the worker fills them."""
    user = db.get(User, app_row.user_id)
    job = db.get(Job, app_row.job_id)
    lang = document_language(job, user, language)
    docs = []
    for kind in (DocumentKind.CV, DocumentKind.COVER_LETTER):
        doc = Document(
            user_id=user.id,
            application_id=app_row.id,
            job_id=job.id,
            kind=kind.value,
            version=next_version(db, app_row.id, kind.value),
            language=lang,
            status=DocumentStatus.GENERATING,
            blocks=[],
        )
        db.add(doc)
        docs.append(doc)
    db.commit()
    return docs


def _fail(db: Session, doc_ids: list[uuid.UUID], label: str) -> None:
    db.rollback()
    for doc_id in doc_ids:
        doc = db.get(Document, doc_id)
        if doc is not None:
            doc.status, doc.error = DocumentStatus.FAILED, label
    db.commit()


def run_generation(db: Session, llm: LLMClient, cv_id: uuid.UUID, letter_id: uuid.UUID) -> None:
    cv_doc, letter_doc = db.get(Document, cv_id), db.get(Document, letter_id)
    if cv_doc is None or letter_doc is None:
        return
    user = db.get(User, cv_doc.user_id)
    job = db.get(Job, cv_doc.job_id)
    facts = verified_facts(db, user)
    if not facts:
        _fail(db, [cv_id, letter_id], "no_verified_facts")
        return
    contact = db.get(ContactDetails, user.id)
    try:
        response = llm.complete(
            db,
            prompt_id=PROMPT_ID,
            prompt_version=PROMPT_VERSION,
            model=get_settings().llm_model_document_writing,
            system=SYSTEM_PROMPT,
            user_message="\n\n".join(
                [
                    wrap("document_language", cv_doc.language),
                    wrap("candidate_facts", fact_payload(facts)),
                    wrap("job", job_payload(job)),
                ]
            ),
            user_id=user.id,
            schema=DocumentDraft,
            max_tokens=12000,
        )
        draft = response.parsed
        cv_doc.blocks = build_cv_blocks(draft.cv, facts, contact, cv_doc.language)
        letter_doc.blocks = build_letter_blocks(draft.letter, job, contact, letter_doc.language)
        cv_doc.status = letter_doc.status = DocumentStatus.CHECKING
        db.commit()
        for doc in (cv_doc, letter_doc):
            check_document(db, llm, doc, facts)
            db.commit()
        audit.record(
            db,
            "documents.generated",
            user_id=user.id,
            details={
                "application_id": str(cv_doc.application_id),
                "cv": str(cv_id),
                "letter": str(letter_id),
            },
        )
        db.commit()
    except (LLMOutputError, LLMRefusalError):
        _fail(db, [cv_id, letter_id], "could_not_write")
    except LLMNotConfiguredError:
        _fail(db, [cv_id, letter_id], "llm_not_configured")
    except LLMUnavailableError:
        _fail(db, [cv_id, letter_id], "llm_unavailable")


def run_recheck(
    db: Session, llm: LLMClient, doc_id: uuid.UUID, block_indexes: list[int] | None
) -> None:
    doc = db.get(Document, doc_id)
    if doc is None:
        return
    user = db.get(User, doc.user_id)
    try:
        check_document(
            db, llm, doc, verified_facts(db, user), set(block_indexes) if block_indexes else None
        )
        db.commit()
    except (LLMOutputError, LLMRefusalError):
        _fail(db, [doc_id], "could_not_check")
    except LLMNotConfiguredError:
        _fail(db, [doc_id], "llm_not_configured")
    except LLMUnavailableError:
        _fail(db, [doc_id], "llm_unavailable")
