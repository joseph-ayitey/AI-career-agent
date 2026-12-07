import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import AuditLog


def record(
    db: Session,
    action: str,
    *,
    user_id: uuid.UUID | None = None,
    details: dict | None = None,
    llm_model: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    cost_usd: Decimal | None = None,
) -> AuditLog:
    """Add an audit entry to the session. The caller commits.

    Never put CV text, email bodies or other personal content in `details`:
    store ids and short labels only.
    """
    entry = AuditLog(
        user_id=user_id,
        action=action,
        details=details or {},
        llm_model=llm_model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
    )
    db.add(entry)
    return entry
