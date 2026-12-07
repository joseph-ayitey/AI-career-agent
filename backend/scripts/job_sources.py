"""Manage job sources without a release (spec, risks: switch a source off).

python scripts/job_sources.py list
python scripts/job_sources.py add greenhouse:acme greenhouse "Acme" '{"board_token": "acme"}'
python scripts/job_sources.py disable greenhouse:acme
python scripts/job_sources.py enable greenhouse:acme
python scripts/job_sources.py run [--force]       # read every enabled source now
"""

import json
import sys
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal  # noqa: E402
from app.jobs.adapters import ADAPTERS  # noqa: E402
from app.jobs.ingest import ensure_default_sources, run_all_sources  # noqa: E402
from app.models import JobSource  # noqa: E402


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    cmd, args = argv[0], argv[1:]
    with SessionLocal() as db:
        ensure_default_sources(db)
        if cmd == "list":
            for s in db.scalars(select(JobSource).order_by(JobSource.id)):
                state = "on " if s.enabled else "off"
                print(
                    f"[{state}] {s.id:32} last run {s.last_run_at} "
                    f"jobs {s.last_count} {s.last_error or ''}"
                )
        elif cmd == "add":
            source_id, kind, name, config = (
                args[0],
                args[1],
                args[2],
                json.loads(args[3] if len(args) > 3 else "{}"),
            )
            if kind not in ADAPTERS:
                print(f"Unknown kind. Choose from: {', '.join(ADAPTERS)}")
                return 1
            db.add(JobSource(id=source_id, kind=kind, name=name, config=config, enabled=True))
            db.commit()
            print(f"Added {source_id}. Terms: {ADAPTERS[kind].terms}")
        elif cmd in ("enable", "disable"):
            source = db.get(JobSource, args[0])
            if source is None:
                print("No such source")
                return 1
            source.enabled = cmd == "enable"
            db.commit()
            print(f"{args[0]} {'enabled' if source.enabled else 'disabled'}")
        elif cmd == "run":
            for result in run_all_sources(db, force="--force" in args):
                print(result)
        else:
            print(__doc__)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
