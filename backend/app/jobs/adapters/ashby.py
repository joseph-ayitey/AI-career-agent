from datetime import timedelta

from app.jobs.adapters.base import PoliteClient, RawJob, SourceError
from app.jobs.normalise import detect_work_mode, html_to_text, parse_datetime

_CONTRACTS = {
    "FullTime": "permanent",
    "PartTime": "part_time",
    "Intern": "internship",
    "Contract": "freelance",
    "Temporary": "temporary",
}
_MODES = {"Remote": "remote", "Hybrid": "hybrid", "OnSite": "onsite"}


class AshbyAdapter:
    """Ashby public Job Postings API, one company board per source.

    config: {"board": "ashby", "company": "Ashby"}
    """

    kind = "ashby"
    terms = (
        "Public Job Postings API, no key needed, for showing a company's listed jobs "
        "(developers.ashbyhq.com/docs/public-job-posting-api). No published rate limit: at "
        "most every 6 hours, one request per run. Unlisted jobs are skipped."
    )
    min_interval = timedelta(hours=6)
    request_delay_seconds = 1.0

    def fetch(self, config: dict, http: PoliteClient) -> list[RawJob]:
        board = config.get("board")
        if not board:
            raise SourceError("missing board in source config")
        data = http.get_json(
            f"https://api.ashbyhq.com/posting-api/job-board/{board}",
            {"includeCompensation": "false"},
        )
        jobs = []
        for j in data.get("jobs", []):
            if j.get("isListed") is False:
                continue
            location = j.get("location")
            jobs.append(
                RawJob(
                    external_id=j["id"],
                    title=(j.get("title") or "").strip(),
                    company=config.get("company") or board,
                    description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
                    url=j.get("jobUrl"),
                    apply_url=j.get("applyUrl") or j.get("jobUrl"),
                    location=location,
                    work_mode=_MODES.get(j.get("workplaceType") or "")
                    or ("remote" if j.get("isRemote") else detect_work_mode(location)),
                    contract_type=_CONTRACTS.get(j.get("employmentType") or ""),
                    posted_at=parse_datetime(j.get("publishedAt")),
                )
            )
        return jobs
