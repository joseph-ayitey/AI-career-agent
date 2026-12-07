"""LLM cost per candidate per day, and for the month (spec F3 and section 7).

    python scripts/cost_report.py [days]   # default: last 14 days

Users are shown by the first 8 characters of their id only.
"""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import cast, func, select
from sqlalchemy.types import Date

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal  # noqa: E402
from app.models import AuditLog  # noqa: E402
from app.services.budget import month_to_date_cost  # noqa: E402


def main(days: int) -> None:
    since = datetime.now(UTC) - timedelta(days=days)
    day = cast(AuditLog.created_at, Date)
    with SessionLocal() as db:
        rows = db.execute(
            select(day, AuditLog.user_id, func.sum(AuditLog.cost_usd), func.count())
            .where(AuditLog.created_at >= since, AuditLog.cost_usd.is_not(None))
            .group_by(day, AuditLog.user_id)
            .order_by(day, AuditLog.user_id)
        ).all()
        print(f"{'date':12} {'user':10} {'calls':>6} {'cost USD':>10}")
        for d, user_id, cost, calls in rows:
            who = str(user_id)[:8] if user_id else "(deleted)"
            print(f"{d.strftime('%d/%m/%Y'):12} {who:10} {calls:>6} {cost:>10.4f}")
        users = {u for _, u, _, _ in rows if u}
        total = sum((c for _, _, c, _ in rows), start=0)
        print(f"\nLast {days} days: {total:.4f} USD across {len(users)} candidates")
        print(f"Month to date (all users): {month_to_date_cost(db):.4f} USD")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 14)
