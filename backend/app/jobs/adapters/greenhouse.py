from datetime import timedelta

from app.jobs.adapters.base import PoliteClient, RawJob, SourceError
from app.jobs.normalise import detect_contract, detect_work_mode, html_to_text, parse_datetime


class GreenhouseAdapter:
    """Greenhouse public Job Board API, one company board per source.

    config: {"board_token": "typeform", "company": "Typeform"}
    """

    kind = "greenhouse"
    terms = (
        "Public Job Board API, no key needed, intended for showing a company's open jobs "
        "(developers.greenhouse.io/job-board.html). No published rate limit: we read each "
        "board at most every 6 hours, one request per run."
    )
    min_interval = timedelta(hours=6)
    request_delay_seconds = 1.0

    def fetch(self, config: dict, http: PoliteClient) -> list[RawJob]:
        token = config.get("board_token")
        if not token:
            raise SourceError("missing board_token in source config")
        data = http.get_json(
            f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs", {"content": "true"}
        )
        jobs = []
        for j in data.get("jobs", []):
            location = (j.get("location") or {}).get("name")
            description = html_to_text(j.get("content"))
            jobs.append(
                RawJob(
                    external_id=str(j["id"]),
                    title=j.get("title", "").strip(),
                    company=j.get("company_name") or config.get("company") or token,
                    description=description,
                    url=j.get("absolute_url"),
                    apply_url=j.get("absolute_url"),
                    location=location,
                    work_mode=detect_work_mode(location, j.get("title")),
                    contract_type=detect_contract(j.get("title"), description[:2000]),
                    language=j.get("language"),
                    posted_at=parse_datetime(j.get("first_published") or j.get("updated_at")),
                )
            )
        return jobs
