"""Monthly LLM budget guard (spec, risks: "monthly budget alert")."""

import logging
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.models import AuditLog

log = logging.getLogger(__name__)


def month_to_date_cost(db: Session, now: datetime | None = None) -> Decimal:
    now = now or datetime.now(UTC)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = db.scalar(select(func.sum(AuditLog.cost_usd)).where(AuditLog.created_at >= start))
    return total or Decimal(0)


def budget_exhausted(db: Session) -> bool:
    limit = get_settings().monthly_budget_usd
    if limit is None:
        return False
    spent = month_to_date_cost(db)
    if spent < Decimal(str(limit)):
        return False
    log.warning("Monthly LLM budget reached: %s of %s USD", spent, limit)
    audit.record(db, "budget.exceeded", details={"spent_usd": str(spent), "limit_usd": limit})
    db.commit()
    return True
