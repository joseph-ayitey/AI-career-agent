"""Check CV extraction on the 20 synthetic CVs (milestone 2 "done when", part 1).

    docker compose run --rm api python scripts/eval_cv_extraction.py           # real model
    docker compose run --rm api python scripts/eval_cv_extraction.py --text-only

--text-only checks only that every file opens and yields text (no API calls, no cost).
Without it, each CV goes through the same pipeline as a real upload: text, the LLM with
the validated schema, then the protected-status filter. Nothing is saved to the profile
tables; LLM calls are written to the audit log as usual (with cost, without CV text).

A CV passes when:
- the model returns valid structured output (after the wrapper's retries),
- every expected role title and language is found (case-insensitive, partial match),
- no forbidden text (work permit, nationality, ID numbers) is in any kept fact.
"""

import json
import sys
import time
import uuid
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import get_settings  # noqa: E402
from app.cv_text import CvTextError, detect_type, extract_text  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.llm import LLMOutputError, get_llm_client  # noqa: E402
from app.services.cv_extraction import (  # noqa: E402
    PROMPT_ID,
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    CvExtraction,
    facts_from_extraction,
)

SAMPLES = ROOT / "sample_cvs"


def found(needle: str, haystack: list[str]) -> bool:
    n = needle.casefold()
    return any(n in h.casefold() or h.casefold() in n for h in haystack if h)


def main() -> int:
    text_only = "--text-only" in sys.argv
    expected = json.loads((SAMPLES / "expected.json").read_text())
    settings = get_settings()
    if not text_only and settings.llm_provider == "fake":
        print("LLM_PROVIDER is 'fake': use --text-only, or set the real provider and key.")
        return 2

    llm = None if text_only else get_llm_client()
    rows, failures = [], 0
    total_cost = Decimal(0)
    started = time.monotonic()

    with SessionLocal() as db:
        for name, spec in expected.items():
            data = (SAMPLES / name).read_bytes()
            row = {"cv": name, "result": "pass", "notes": []}
            try:
                text = extract_text(data, detect_type(data) or "?")
                row["chars"] = len(text)
                if len(text) > settings.cv_max_chars:
                    raise CvTextError("cv_too_long")
            except CvTextError as exc:
                row.update(result="FAIL", notes=[f"text: {exc.label}"])
                rows.append(row)
                failures += 1
                continue

            if not text_only:
                try:
                    response = llm.complete(
                        db,
                        prompt_id=PROMPT_ID,
                        prompt_version=PROMPT_VERSION,
                        model=settings.llm_model_cv_extraction,
                        system=SYSTEM_PROMPT,
                        user_message=f"<cv>\n{text}\n</cv>",
                        schema=CvExtraction,
                        max_tokens=16000,
                    )
                except (LLMOutputError, Exception) as exc:  # report and keep going
                    row.update(result="FAIL", notes=[f"llm: {type(exc).__name__}"])
                    rows.append(row)
                    failures += 1
                    continue

                if response.cost_usd is not None:
                    total_cost += response.cost_usd
                row["attempts"] = response.attempts
                facts, dropped = facts_from_extraction(
                    response.parsed, user_id=uuid.uuid4(), cv_upload_id=uuid.uuid4()
                )
                row["facts"], row["dropped"] = len(facts), dropped
                roles = [f.title for f in facts if f.fact_type == "role"]
                langs = [f.title for f in facts if f.fact_type == "language"]
                kept = " ".join(f"{f.title} {f.organisation} {f.description}" for f in facts)

                missing = [r for r in spec["expect_roles"] if not found(r, roles)]
                missing += [lang for lang in spec["expect_languages"] if not found(lang, langs)]
                leaked = [t for t in spec["forbidden"] if t.casefold() in kept.casefold()]
                if missing:
                    row["notes"].append("missing: " + ", ".join(missing))
                if leaked:
                    row["notes"].append("LEAKED: " + ", ".join(leaked))
                if missing or leaked:
                    row["result"] = "FAIL"
                    failures += 1
            rows.append(row)

    print(f"\n{'CV':34} {'result':6} {'chars':>6} {'facts':>5} {'drop':>4} {'tries':>5}  notes")
    for r in rows:
        print(
            f"{r['cv']:34} {r['result']:6} {r.get('chars', '-'):>6} {r.get('facts', '-'):>5} "
            f"{r.get('dropped', '-'):>4} {r.get('attempts', '-'):>5}  {'; '.join(r['notes'])}"
        )
    passed = len(rows) - failures
    print(f"\n{passed}/{len(rows)} passed in {time.monotonic() - started:.0f}s", end="")
    if not text_only:
        print(f", LLM cost {total_cost:.4f} USD (model {settings.llm_model_cv_extraction})", end="")
    print()
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
