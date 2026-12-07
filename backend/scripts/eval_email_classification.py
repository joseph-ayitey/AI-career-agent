"""Check email sorting against the hand-labelled test set before launch (spec F7).

    python scripts/eval_email_classification.py           # LLM_PROVIDER from .env
    python scripts/eval_email_classification.py --demo    # demo rules, no key

Data: eval/emails_labelled.json (invented). Prints accuracy and every miss.
The accuracy bar is a team decision; set it before the pilot.
"""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.llm import get_llm_client  # noqa: E402
from app.llm.client import LLMClient  # noqa: E402
from app.llm.demo import DemoProvider  # noqa: E402
from app.llm.pricing import Pricing  # noqa: E402
from app.llm.tags import wrap  # noqa: E402
from app.services.gmail import (  # noqa: E402
    CLASSIFY_PROMPT_ID,
    CLASSIFY_SYSTEM,
    CLASSIFY_VERSION,
    EmailClassification,
)

DATA = Path(__file__).resolve().parent.parent / "eval" / "emails_labelled.json"


def main(demo: bool) -> int:
    emails = json.loads(DATA.read_text())["emails"]
    llm = (
        LLMClient(DemoProvider(0), Pricing.from_file("app/llm/pricing.json"))
        if demo
        else get_llm_client()
    )
    misses, confusion = [], Counter()
    with SessionLocal() as db:
        for e in emails:
            result = llm.complete(
                db,
                prompt_id=CLASSIFY_PROMPT_ID,
                prompt_version=CLASSIFY_VERSION,
                model=get_settings().llm_model_email_classification,
                system=CLASSIFY_SYSTEM,
                user_message=wrap("tracked_applications", [])
                + "\n\n"
                + wrap("email", {"from": e["from"], "subject": e["subject"], "body": e["body"]}),
                schema=EmailClassification,
                max_tokens=1000,
            ).parsed
            confusion[(e["label"], result.category)] += 1
            if result.category != e["label"]:
                misses.append(f"{e['subject']!r}: expected {e['label']}, got {result.category}")
    correct = len(emails) - len(misses)
    print(f"Accuracy: {correct}/{len(emails)} ({correct / len(emails):.0%})")
    for m in misses:
        print(f"  {m}")
    return 0


if __name__ == "__main__":
    sys.exit(main("--demo" in sys.argv))
