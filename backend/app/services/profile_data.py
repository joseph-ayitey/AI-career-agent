"""How verified facts are handed to AI steps. Only verified facts ever get here."""

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Preferences, ProfileFact, User
from app.services.account import verified_facts


def fact_payload(facts: list[ProfileFact]) -> list[dict]:
    out = []
    for f in facts:
        item = {"id": str(f.id), "type": f.fact_type, "title": f.title}
        for key in ("organisation", "level", "start_date", "end_date", "description"):
            value = getattr(f, key)
            if value:
                item[key] = value
        if f.is_current:
            item["current"] = True
        if f.parent_id:
            item["part_of"] = str(f.parent_id)
        out.append(item)
    return out


def fact_text(f: ProfileFact) -> str:
    return " ".join(p for p in (f.title, f.organisation, f.level, f.description) if p)


def preferences_of(db: Session, user_id) -> Preferences | None:
    return db.scalar(select(Preferences).where(Preferences.user_id == user_id))


def preferences_payload(prefs: Preferences | None) -> dict:
    """What the scorer may see. The salary floor is left out: filtering only."""
    if prefs is None:
        return {}
    return {
        "target_titles": prefs.target_titles,
        "locations": prefs.locations,
        "work_modes": prefs.work_modes,
        "contract_types": prefs.contract_types,
        "work_languages": prefs.work_languages,
    }


def profile_text(facts: list[ProfileFact], prefs: Preferences | None) -> str:
    titles = " ".join(prefs.target_titles) if prefs else ""
    # Target titles twice: they say most about which jobs are wanted.
    return f"{titles}\n{titles}\n" + "\n".join(fact_text(f) for f in facts)


def profile_version(facts: list[ProfileFact], prefs: Preferences | None) -> str:
    """Changes whenever a verified fact or a preference changes: matches are re-scored."""
    data = {"facts": fact_payload(facts), "prefs": preferences_payload(prefs)}
    if prefs is not None:
        data["salary"] = [prefs.min_salary, prefs.salary_currency]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def load_profile(db: Session, user: User) -> tuple[list[ProfileFact], Preferences | None]:
    return verified_facts(db, user), preferences_of(db, user.id)
