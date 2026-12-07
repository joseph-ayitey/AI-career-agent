"""The claim check (spec F4): every sentence must trace back to a verified fact.

It runs after generation, as a separate step that does not see the writer's own
citations. The LLM links each sentence to the facts that support it; then code applies
rules the model cannot talk its way around:

- every cited id must be one of the candidate's verified facts;
- every number in the sentence must appear in the cited facts (catches invented
  figures, years and percentages);
- sentences about protected status (work permits, nationality...) are never accepted;
- a sentence with no supporting fact is unsupported.

Unsupported claims block export until the candidate edits or removes them.
"""

import re

from pydantic import BaseModel, Field
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.config import get_settings
from app.llm import LLMClient
from app.llm.tags import wrap
from app.models import Claim, ClaimStatus, Document, DocumentStatus, ProfileFact
from app.sensitive import mentions_protected_status
from app.services.profile_data import fact_payload

PROMPT_ID = "claim.check"
PROMPT_VERSION = 1

SYSTEM_PROMPT = """You are a strict fact checker for job application documents. You get \
numbered sentences from a CV, cover letter or screening answer, and the candidate's \
verified profile facts, each with an id.

For each sentence, decide whether everything it says about the candidate is supported by \
the facts. Cite every fact id that supports it in fact_ids.

- supported = true only if each claim in the sentence (role, employer, skill, duty, result, \
number, date, level, qualification) is stated in or directly follows from the cited facts.
- Fair rewording is fine ("led a team of six" is supported by "Lead a team of six"). \
Inflation is not ("managed the warehouse" is not supported by "worked in the warehouse").
- Statements of motivation or interest ("I would like to bring this experience to your \
team") are supported only if the experience they refer to is in the cited facts.
- If any part is unsupported, set supported = false and quote that part in \
unsupported_part.
Check every sentence; do not skip any."""


class SentenceVerdict(BaseModel):
    n: int
    fact_ids: list[str] = Field(default_factory=list)
    supported: bool
    unsupported_part: str | None = None


class ClaimCheckResult(BaseModel):
    verdicts: list[SentenceVerdict]


# Split after . ! ? when followed by space and an uppercase letter, digit or quote.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[\"'¿¡(A-ZÀ-ÖØ-Þ0-9])")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENTENCE_END.split(text.strip())]
    return [p for p in parts if p]


def numbers_in(text: str) -> set[str]:
    return {n.replace(",", ".") for n in _NUMBER.findall(text)}


_WORD_NUMBERS = {
    "1": ["one", "uno", "una", "un"],
    "2": ["two", "dos"],
    "3": ["three", "tres"],
    "4": ["four", "cuatro", "quatre"],
    "5": ["five", "cinco", "cinc"],
    "6": ["six", "seis", "sis"],
    "7": ["seven", "siete", "set"],
    "8": ["eight", "ocho", "vuit"],
    "9": ["nine", "nueve", "nou"],
    "10": ["ten", "diez", "deu"],
}


def numbers_supported(sentence: str, facts: list[ProfileFact]) -> bool:
    found = numbers_in(sentence)
    if not found:
        return True
    source = " ".join(
        " ".join(
            str(v)
            for v in (f.title, f.organisation, f.description, f.level, f.start_date, f.end_date)
            if v
        )
        for f in facts
    ).lower()
    available = numbers_in(source)
    for n in found:
        if n in available:
            continue
        # "6" is fine when the fact says "six".
        if any(re.search(rf"\b{w}\b", source) for w in _WORD_NUMBERS.get(n, [])):
            continue
        return False
    return True


def judge(
    sentence: str,
    verdict: SentenceVerdict | None,
    verified: dict[str, ProfileFact],
) -> tuple[str, list[str], str | None]:
    """Apply the code rules to one sentence. Returns (status, fact_ids, reason)."""
    if mentions_protected_status(sentence):
        return ClaimStatus.UNSUPPORTED, [], "protected_topic"
    if verdict is None:
        return ClaimStatus.UNSUPPORTED, [], "not_checked"
    ids = list(dict.fromkeys(verdict.fact_ids))
    if any(i not in verified for i in ids):
        return ClaimStatus.UNSUPPORTED, [i for i in ids if i in verified], "unknown_fact"
    if not verdict.supported or not ids:
        return ClaimStatus.UNSUPPORTED, ids, "no_source"
    if not numbers_supported(sentence, [verified[i] for i in ids]):
        return ClaimStatus.UNSUPPORTED, ids, "number_not_in_facts"
    return ClaimStatus.SUPPORTED, ids, None


def check_sentences(
    db: Session,
    llm: LLMClient,
    sentences: list[str],
    facts: list[ProfileFact],
    user_id,
) -> list[tuple[str, list[str], str | None]]:
    """Check free-text sentences against verified facts. One LLM call for all of them."""
    if not sentences:
        return []
    verified = {str(f.id): f for f in facts}
    response = llm.complete(
        db,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        model=get_settings().llm_model_claim_check,
        system=SYSTEM_PROMPT,
        user_message=wrap("facts", fact_payload(facts))
        + "\n\n"
        + wrap("sentences", [{"n": i, "text": s} for i, s in enumerate(sentences)]),
        user_id=user_id,
        schema=ClaimCheckResult,
        max_tokens=8000,
    )
    by_n = {v.n: v for v in response.parsed.verdicts}
    return [judge(s, by_n.get(i), verified) for i, s in enumerate(sentences)]


def check_document(
    db: Session,
    llm: LLMClient,
    doc: Document,
    facts: list[ProfileFact],
    block_indexes: set[int] | None = None,
) -> None:
    """(Re)check a document's claims. With block_indexes, only those blocks are rechecked."""
    verified = {str(f.id): f for f in facts}
    if block_indexes is None:
        db.execute(delete(Claim).where(Claim.document_id == doc.id))
        targets = set(range(len(doc.blocks)))
    else:
        db.execute(
            delete(Claim).where(Claim.document_id == doc.id, Claim.block_index.in_(block_indexes))
        )
        targets = block_indexes

    to_llm: list[tuple[int, int, str]] = []
    for bi in sorted(targets):
        if bi >= len(doc.blocks):
            continue
        block = doc.blocks[bi]
        if not block.get("checked"):
            continue
        if block.get("source") == "fact":
            # Built by code from facts: supported when every fact is still verified.
            ids = block.get("fact_ids", [])
            ok = bool(ids) and all(i in verified for i in ids)
            db.add(
                Claim(
                    document_id=doc.id,
                    block_index=bi,
                    sentence_index=0,
                    text=block["text"],
                    fact_ids=[i for i in ids if i in verified],
                    status=ClaimStatus.SUPPORTED if ok else ClaimStatus.UNSUPPORTED,
                    reason=None if ok else "unknown_fact",
                )
            )
            continue
        for si, sentence in enumerate(split_sentences(block["text"])):
            to_llm.append((bi, si, sentence))

    results = check_sentences(db, llm, [s for _, _, s in to_llm], facts, doc.user_id)
    for (bi, si, sentence), (status, ids, reason) in zip(to_llm, results, strict=True):
        db.add(
            Claim(
                document_id=doc.id,
                block_index=bi,
                sentence_index=si,
                text=sentence,
                fact_ids=ids,
                status=status,
                reason=reason,
            )
        )
    db.flush()
    db.refresh(doc)
    unsupported = any(c.status == ClaimStatus.UNSUPPORTED for c in doc.claims)
    doc.status = DocumentStatus.NEEDS_FIXES if unsupported else DocumentStatus.READY
    doc.error = None
