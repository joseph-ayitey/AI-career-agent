from datetime import timedelta

from app.jobs.adapters.base import PoliteClient, RawJob, SourceError
from app.jobs.normalise import detect_contract, detect_work_mode, parse_datetime

_MODES = {"remote": "remote", "hybrid": "hybrid", "on-site": "onsite", "onsite": "onsite"}


class LeverAdapter:
    """Lever public Postings API, one company per source.

    config: {"site": "spotify", "company": "Spotify"}
    """

    kind = "lever"
    terms = (
        "Public Postings API, no key needed, for listing a company's published jobs "
        "(github.com/lever/postings-api). No published rate limit: at most every 6 hours, "
        "one request per run."
    )
    min_interval = timedelta(hours=6)
    request_delay_seconds = 1.0

    def fetch(self, config: dict, http: PoliteClient) -> list[RawJob]:
        site = config.get("site")
        if not site:
            raise SourceError("missing site in source config")
        data = http.get_json(f"https://api.lever.co/v0/postings/{site}", {"mode": "json"})
        if not isinstance(data, list):
            raise SourceError("unexpected response shape")
        jobs = []
        for j in data:
            cats = j.get("categories") or {}
            location = cats.get("location")
            parts = [j.get("descriptionPlain") or ""]
            for item in j.get("lists") or []:
                parts.append(item.get("text", ""))
            parts.append(j.get("additionalPlain") or "")
            description = "\n\n".join(p.strip() for p in parts if p and p.strip())
            mode = _MODES.get((j.get("workplaceType") or "").lower())
            jobs.append(
                RawJob(
                    external_id=j["id"],
                    title=(j.get("text") or "").strip(),
                    company=config.get("company") or site,
                    description=description,
                    url=j.get("hostedUrl"),
                    apply_url=j.get("applyUrl") or j.get("hostedUrl"),
                    location=location,
                    country=(j.get("country") or None),
                    work_mode=mode or detect_work_mode(location),
                    contract_type=detect_contract(cats.get("commitment"), j.get("text")),
                    posted_at=parse_datetime(j.get("createdAt")),
                )
            )
        return jobs
