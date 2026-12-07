"""Check the claim check against planted fabrications (spec milestone 4: every
fabricated claim we plant is caught).

    python scripts/eval_claim_check.py            # uses LLM_PROVIDER from .env
    python scripts/eval_claim_check.py --demo     # demo rules, no key, no cost

Data: eval/claims_planted.json (invented). Exit code 1 if any fabrication escapes.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal  # noqa: E402
from app.llm import get_llm_client  # noqa: E402
from app.llm.client import LLMClient  # noqa: E402
from app.llm.demo import DemoProvider  # noqa: E402
from app.llm.pricing import Pricing  # noqa: E402
from app.models import ProfileFact  # noqa: E402
from app.services.claim_check import check_sentences  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "eval" / "claims_planted.json"


def main(demo: bool) -> int:
    data = json.loads(DATA.read_text())
    facts = [
        ProfileFact(
            id=f["id"],
            fact_type=f["type"],
            title=f["title"],
            organisation=f.get("organisation"),
            description=f.get("description"),
            level=f.get("level"),
            start_date=f.get("start_date"),
            end_date=f.get("end_date"),
            is_current=f.get("current", False),
            parent_id=f.get("part_of"),
        )
        for f in data["facts"]
    ]
    llm = (
        LLMClient(DemoProvider(0), Pricing.from_file("app/llm/pricing.json"))
        if demo
        else get_llm_client()
    )
    sentences = [s["text"] for s in data["sentences"]]
    with SessionLocal() as db:
        verdicts = check_sentences(db, llm, sentences, facts, None)
    escaped, false_alarms = [], []
    for item, (status, _ids, reason) in zip(data["sentences"], verdicts, strict=True):
        ok = status == "supported"
        if not item["supported"] and ok:
            escaped.append(item["text"])
        if item["supported"] and not ok:
            false_alarms.append(f"{item['text']} ({reason})")
    planted = sum(1 for s in data["sentences"] if not s["supported"])
    print(f"Fabrications caught: {planted - len(escaped)}/{planted}")
    for t in escaped:
        print(f"  ESCAPED: {t}")
    print(f"True sentences flagged by mistake: {len(false_alarms)}")
    for t in false_alarms:
        print(f"  flagged: {t}")
    return 1 if escaped else 0


if __name__ == "__main__":
    sys.exit(main("--demo" in sys.argv))
