"""Tracker (F6), application pack (F5) and documents (F4)."""

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.deps import get_current_user
from app.models import (
    Application,
    ApplicationStatus,
    Claim,
    ClaimStatus,
    Document,
    DocumentStatus,
    Email,
    Job,
    ScreeningAnswer,
    User,
)
from app.routers.jobs import JobDetailOut, JobOut, job_out
from app.sensitive import mentions_protected_status
from app.services.account import verified_facts
from app.services.documents import start_generation
from app.services.render import render_docx, render_pdf
from app.services.screening import add_questions, ensure_common_questions
from app.services.tracker import DuplicateApplication, change_status, get_or_create, pilot_metrics
from app.storage import Storage, get_storage, user_prefix
from app.tasks import Queue, get_queue

router = APIRouter(tags=["applications"])


# --- Schemas ------------------------------------------------------------------------


class EventOut(BaseModel):
    from_status: str | None
    to_status: str
    source: str
    created_at: datetime


class ApplicationOut(BaseModel):
    id: uuid.UUID
    status: str
    notes: str | None
    applied_at: datetime | None
    created_at: datetime
    updated_at: datetime
    job: JobOut
    pending_suggestions: int = 0


class ClaimOut(BaseModel):
    block_index: int
    sentence_index: int
    text: str
    fact_ids: list[str]
    status: str
    reason: str | None


class DocumentOut(BaseModel):
    id: uuid.UUID
    kind: str
    version: int
    language: str
    status: str
    error: str | None
    blocks: list[dict]
    claims: list[ClaimOut]
    exported_at: datetime | None
    edit_level: str | None
    created_at: datetime


class DocumentSummary(BaseModel):
    id: uuid.UUID
    kind: str
    version: int
    status: str
    created_at: datetime


class QuestionOut(BaseModel):
    id: int
    question: str
    sensitive_category: str | None
    answer: str | None
    fact_ids: list[str]
    state: str


class EmailBrief(BaseModel):
    id: uuid.UUID
    subject: str
    sender: str
    category: str
    received_at: datetime | None


class PackOut(BaseModel):
    application: ApplicationOut
    job: JobDetailOut
    documents: list[DocumentOut]
    versions: list[DocumentSummary]
    questions: list[QuestionOut]
    events: list[EventOut]
    emails: list[EmailBrief]
    has_verified_facts: bool


class CreateIn(BaseModel):
    job_id: uuid.UUID


class UpdateIn(BaseModel):
    status: ApplicationStatus | None = None
    notes: str | None = Field(None, max_length=5000)
    force: bool = False


class GenerateIn(BaseModel):
    language: Literal["en", "es", "ca"] | None = None


class BlockIn(BaseModel):
    text: str = Field(min_length=1, max_length=3000)


class DocPatchIn(BaseModel):
    edit_level: Literal["none", "light", "heavy"] | None = None


class QuestionsIn(BaseModel):
    questions: list[str] = Field(min_length=1, max_length=30)


class AnswerIn(BaseModel):
    answer: str = Field(max_length=5000)


# --- Helpers ------------------------------------------------------------------------


def _own_app(db: Session, user: User, app_id: uuid.UUID) -> Application:
    row = db.get(Application, app_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Application not found")
    return row


def _own_doc(db: Session, user: User, doc_id: uuid.UUID) -> Document:
    doc = db.get(Document, doc_id)
    if doc is None or doc.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return doc


def _app_out(db: Session, row: Application, user_id: uuid.UUID) -> ApplicationOut:
    from app.services.tracker import is_forward

    suggested = db.scalars(
        select(Email.suggested_status).where(
            Email.application_id == row.id, Email.suggestion_state == "pending"
        )
    ).all()
    # Only suggestions that would still move the application forward.
    pending = sum(1 for s in suggested if s and is_forward(row.status, s))
    return ApplicationOut(
        id=row.id,
        status=row.status,
        notes=row.notes,
        applied_at=row.applied_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
        job=job_out(db.get(Job, row.job_id), user_id),
        pending_suggestions=pending,
    )


def doc_out(doc: Document) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        kind=doc.kind,
        version=doc.version,
        language=doc.language,
        status=doc.status,
        error=doc.error,
        blocks=doc.blocks,
        claims=[
            ClaimOut(
                block_index=c.block_index,
                sentence_index=c.sentence_index,
                text=c.text,
                fact_ids=c.fact_ids,
                status=c.status,
                reason=c.reason,
            )
            for c in doc.claims
        ],
        exported_at=doc.exported_at,
        edit_level=doc.edit_level,
        created_at=doc.created_at,
    )


def _question_out(q: ScreeningAnswer) -> QuestionOut:
    return QuestionOut(
        id=q.id,
        question=q.question,
        sensitive_category=q.sensitive_category,
        answer=q.answer,
        fact_ids=q.fact_ids,
        state=q.state,
    )


def _duplicate_error(exc: DuplicateApplication) -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT,
        {
            "code": "duplicate",
            "message": "You have already applied to this job.",
            "other_application_id": str(exc.other.id),
            "job_title": exc.job.title,
            "company": exc.job.company,
        },
    )


# --- Tracker ------------------------------------------------------------------------


@router.get("/applications", response_model=list[ApplicationOut])
def list_applications(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Application)
        .where(Application.user_id == user.id)
        .order_by(Application.updated_at.desc())
    ).all()
    return [_app_out(db, r, user.id) for r in rows]


@router.get("/applications/stats")
def application_stats(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict:
    return pilot_metrics(db, user.id)


@router.post("/applications", response_model=ApplicationOut)
def save_job(
    body: CreateIn,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.jobs.ingest import visible_to

    job = db.scalar(select(Job).where(Job.id == body.job_id, visible_to(user.id)))
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    row, created = get_or_create(db, user.id, job.id)
    db.commit()
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return _app_out(db, row, user.id)


@router.get("/applications/{app_id}", response_model=PackOut)
def get_pack(
    app_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    row = _own_app(db, user, app_id)
    docs = db.scalars(
        select(Document).where(Document.application_id == row.id).order_by(Document.version.desc())
    ).all()
    latest: dict[str, Document] = {}
    for d in docs:
        latest.setdefault(d.kind, d)
    questions = db.scalars(
        select(ScreeningAnswer)
        .where(ScreeningAnswer.application_id == row.id)
        .order_by(ScreeningAnswer.position, ScreeningAnswer.id)
    ).all()
    emails = db.scalars(
        select(Email).where(Email.application_id == row.id).order_by(Email.received_at.desc())
    ).all()
    return PackOut(
        application=_app_out(db, row, user.id),
        job=job_out(db.get(Job, row.job_id), user.id, detail=True),
        documents=[doc_out(d) for d in sorted(latest.values(), key=lambda d: d.kind != "cv")],
        versions=[
            DocumentSummary(
                id=d.id, kind=d.kind, version=d.version, status=d.status, created_at=d.created_at
            )
            for d in docs
        ],
        questions=[_question_out(q) for q in questions],
        events=[
            EventOut(
                from_status=e.from_status,
                to_status=e.to_status,
                source=e.source,
                created_at=e.created_at,
            )
            for e in row.events
        ],
        emails=[
            EmailBrief(
                id=e.id,
                subject=e.subject,
                sender=e.sender,
                category=e.user_category or e.category,
                received_at=e.received_at,
            )
            for e in emails
        ],
        has_verified_facts=bool(verified_facts(db, user)),
    )


@router.patch("/applications/{app_id}", response_model=ApplicationOut)
def update_application(
    app_id: uuid.UUID,
    body: UpdateIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _own_app(db, user, app_id)
    if body.notes is not None:
        row.notes = body.notes.strip() or None
    if body.status is not None:
        try:
            change_status(db, row, body.status, force=body.force)
        except DuplicateApplication as exc:
            db.rollback()
            raise _duplicate_error(exc) from exc
    db.commit()
    db.refresh(row)
    return _app_out(db, row, user.id)


@router.delete("/applications/{app_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_application(
    app_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: Storage = Depends(get_storage),
):
    row = _own_app(db, user, app_id)
    for doc in db.scalars(select(Document).where(Document.application_id == row.id)):
        storage.delete_prefix(f"{user_prefix(user.id)}documents/{doc.id}/")
    db.delete(row)
    audit.record(
        db, "application.deleted", user_id=user.id, details={"application_id": str(app_id)}
    )
    db.commit()


# --- Documents (F4) -----------------------------------------------------------------


@router.post("/applications/{app_id}/documents", status_code=status.HTTP_202_ACCEPTED)
def generate_documents(
    app_id: uuid.UUID,
    body: GenerateIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    queue: Queue = Depends(get_queue),
):
    row = _own_app(db, user, app_id)
    if not verified_facts(db, user):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "no_verified_facts", "message": "Confirm some profile facts first."},
        )
    busy = db.scalar(
        select(Document.id).where(
            Document.application_id == row.id,
            Document.status.in_([DocumentStatus.GENERATING, DocumentStatus.CHECKING]),
        )
    )
    if busy:
        raise HTTPException(
            status.HTTP_409_CONFLICT, {"code": "busy", "message": "Documents are being prepared."}
        )
    if row.status == ApplicationStatus.SAVED:
        change_status(db, row, ApplicationStatus.PREPARING)
    cv_doc, letter_doc = start_generation(db, row, body.language)
    queue.enqueue("documents.generate", str(cv_doc.id), str(letter_doc.id))
    return {"cv_id": str(cv_doc.id), "letter_id": str(letter_doc.id)}


@router.get("/documents/{doc_id}", response_model=DocumentOut)
def get_document(
    doc_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return doc_out(_own_doc(db, user, doc_id))


def _editable(doc: Document) -> None:
    if doc.status == DocumentStatus.EXPORTED:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "exported", "message": "Exported documents can't change. Make a new version."},
        )
    if doc.status in (DocumentStatus.GENERATING, DocumentStatus.CHECKING):
        raise HTTPException(
            status.HTTP_409_CONFLICT, {"code": "busy", "message": "Still checking."}
        )


@router.patch("/documents/{doc_id}/blocks/{index}", response_model=DocumentOut)
def edit_block(
    doc_id: uuid.UUID,
    index: int,
    body: BlockIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    queue: Queue = Depends(get_queue),
):
    """Edit one written sentence group. The claim check runs again on it."""
    doc = _own_doc(db, user, doc_id)
    _editable(doc)
    if not 0 <= index < len(doc.blocks):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such block")
    block = doc.blocks[index]
    if block.get("source") != "writer":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "This line comes straight from your profile. Edit the fact in your profile instead.",
        )
    if mentions_protected_status(body.text):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Leave out work authorisation, immigration status and nationality.",
        )
    blocks = [dict(b) for b in doc.blocks]
    blocks[index]["text"] = body.text.strip()
    doc.blocks = blocks
    doc.status = DocumentStatus.CHECKING
    db.commit()
    queue.enqueue("documents.recheck", str(doc.id), str(index))
    db.refresh(doc)
    return doc_out(doc)


@router.delete("/documents/{doc_id}/blocks/{index}", response_model=DocumentOut)
def remove_block(
    doc_id: uuid.UUID,
    index: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = _own_doc(db, user, doc_id)
    _editable(doc)
    if not 0 <= index < len(doc.blocks):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such block")
    if doc.blocks[index].get("source") in ("contact",):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Change contact details in your profile.")
    doc.blocks = [b for i, b in enumerate(doc.blocks) if i != index]
    for claim in [c for c in doc.claims if c.block_index == index]:
        db.delete(claim)
    db.flush()
    db.execute(
        update(Claim)
        .where(Claim.document_id == doc.id, Claim.block_index > index)
        .values(block_index=Claim.block_index - 1)
    )
    db.flush()
    db.refresh(doc)
    unsupported = any(c.status == ClaimStatus.UNSUPPORTED for c in doc.claims)
    doc.status = DocumentStatus.NEEDS_FIXES if unsupported else DocumentStatus.READY
    db.commit()
    db.refresh(doc)
    return doc_out(doc)


@router.post("/documents/{doc_id}/recheck", status_code=status.HTTP_202_ACCEPTED)
def recheck_document(
    doc_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    queue: Queue = Depends(get_queue),
):
    doc = _own_doc(db, user, doc_id)
    if doc.status == DocumentStatus.FAILED and not doc.blocks:
        raise HTTPException(
            status.HTTP_409_CONFLICT, {"code": "empty", "message": "Generate again."}
        )
    _editable(doc)
    doc.status = DocumentStatus.CHECKING
    db.commit()
    queue.enqueue("documents.recheck", str(doc.id), "")
    return {"queued": True}


@router.patch("/documents/{doc_id}", response_model=DocumentOut)
def patch_document(
    doc_id: uuid.UUID,
    body: DocPatchIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Pilot metric (spec section 7): how much the candidate edited before sending."""
    doc = _own_doc(db, user, doc_id)
    doc.edit_level = body.edit_level
    db.commit()
    db.refresh(doc)
    return doc_out(doc)


@router.post("/documents/{doc_id}/export", response_model=DocumentOut)
def export_document(
    doc_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: Storage = Depends(get_storage),
):
    doc = _own_doc(db, user, doc_id)
    if doc.status == DocumentStatus.EXPORTED:
        return doc_out(doc)
    if doc.status != DocumentStatus.READY or any(
        c.status != ClaimStatus.SUPPORTED for c in doc.claims
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "code": "unsupported_claims",
                "message": "Fix or remove the highlighted sentences before exporting.",
            },
        )
    base = f"{user_prefix(user.id)}documents/{doc.id}/"
    name = f"{doc.kind}-v{doc.version}"
    storage.put(f"{base}{name}.pdf", render_pdf(doc.blocks), "application/pdf")
    storage.put(
        f"{base}{name}.docx",
        render_docx(doc.blocks),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    doc.pdf_key, doc.docx_key = f"{base}{name}.pdf", f"{base}{name}.docx"
    doc.status = DocumentStatus.EXPORTED
    doc.exported_at = datetime.now(UTC)
    audit.record(db, "document.exported", user_id=user.id, details={"document_id": str(doc.id)})
    db.commit()
    db.refresh(doc)
    return doc_out(doc)


@router.get("/documents/{doc_id}/download")
def download_document(
    doc_id: uuid.UUID,
    format: Literal["pdf", "docx"] = "pdf",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: Storage = Depends(get_storage),
):
    doc = _own_doc(db, user, doc_id)
    key = doc.pdf_key if format == "pdf" else doc.docx_key
    if doc.status != DocumentStatus.EXPORTED or not key:
        raise HTTPException(status.HTTP_409_CONFLICT, "Export the document first.")
    media = (
        "application/pdf"
        if format == "pdf"
        else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    filename = f"{'CV' if doc.kind == 'cv' else 'Cover-letter'}-v{doc.version}.{format}"
    return Response(
        storage.get(key),
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/documents/{doc_id}/new-version", response_model=DocumentOut)
def new_version(
    doc_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Exported documents are immutable; edits go into a copy with the next version number."""
    from app.services.documents import next_version

    doc = _own_doc(db, user, doc_id)
    copy = Document(
        user_id=doc.user_id,
        application_id=doc.application_id,
        job_id=doc.job_id,
        kind=doc.kind,
        version=next_version(db, doc.application_id, doc.kind),
        language=doc.language,
        blocks=[dict(b) for b in doc.blocks],
        status=DocumentStatus.READY,
    )
    db.add(copy)
    db.flush()
    unsupported = False
    for c in doc.claims:
        db.add(
            Claim(
                document_id=copy.id,
                block_index=c.block_index,
                sentence_index=c.sentence_index,
                text=c.text,
                fact_ids=list(c.fact_ids),
                status=c.status,
                reason=c.reason,
            )
        )
        unsupported = unsupported or c.status != ClaimStatus.SUPPORTED
    copy.status = DocumentStatus.NEEDS_FIXES if unsupported else DocumentStatus.READY
    db.commit()
    db.refresh(copy)
    return doc_out(copy)


# --- Screening questions (F5) -------------------------------------------------------


@router.post("/applications/{app_id}/questions", response_model=list[QuestionOut], status_code=201)
def add_screening_questions(
    app_id: uuid.UUID,
    body: QuestionsIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    queue: Queue = Depends(get_queue),
):
    row = _own_app(db, user, app_id)
    added = add_questions(db, row, body.questions)
    if any(q.state == "pending" for q in added):
        queue.enqueue("screening.draft", str(row.id), user.language)
    return [_question_out(q) for q in added]


@router.post("/applications/{app_id}/questions/draft", status_code=status.HTTP_202_ACCEPTED)
def draft_answers(
    app_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    queue: Queue = Depends(get_queue),
):
    """Add the common questions (first time) and draft answers to every pending one."""
    row = _own_app(db, user, app_id)
    job = db.get(Job, row.job_id)
    lang = job.language if job.language in ("en", "es", "ca") else user.language
    ensure_common_questions(db, row, lang)
    for q in db.scalars(
        select(ScreeningAnswer).where(
            ScreeningAnswer.application_id == row.id, ScreeningAnswer.state == "failed"
        )
    ):
        q.state = "pending"
    db.commit()
    queue.enqueue("screening.draft", str(row.id), lang)
    return {"queued": True}


def _own_question(db: Session, user: User, qid: int) -> ScreeningAnswer:
    q = db.get(ScreeningAnswer, qid)
    if q is None or db.get(Application, q.application_id).user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Question not found")
    return q


@router.patch("/questions/{qid}", response_model=QuestionOut)
def edit_answer(
    qid: int, body: AnswerIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    q = _own_question(db, user, qid)
    if q.sensitive_category:
        # Least data: answers to sensitive questions are typed into the employer's form only.
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Answer this one directly in the application form."
        )
    q.answer = body.answer.strip() or None
    q.state = "edited" if q.answer else "no_facts"
    db.commit()
    return _question_out(q)


@router.delete("/questions/{qid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_question(
    qid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    db.delete(_own_question(db, user, qid))
    db.commit()
