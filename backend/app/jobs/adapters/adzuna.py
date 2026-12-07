from datetime import timedelta

from app.config import get_settings
from app.jobs.adapters.base import PoliteClient, RawJob, SourceError
from app.jobs.normalise import detect_work_mode, parse_datetime

_CONTRACTS = {"permanent": "permanent", "contract": "temporary"}


class AdzunaAdapter:
    """Adzuna Search API: broad coverage for Spain, the UK and other markets.

    config: {"country": "es", "what": "desarrollador", "where": "Barcelona", "pages": 2}
    Needs ADZUNA_APP_ID and ADZUNA_APP_KEY (free developer account at developer.adzuna.com).
    """

    kind = "adzuna"
    terms = (
        "Adzuna API with a registered app id and key; terms at developer.adzuna.com. The "
        "free tier allows a limited number of calls per day and per minute: we read at most "
        "every 12 hours, up to 5 pages per run, 2 seconds apart. Listings link back to "
        "Adzuna, as their terms require."
    )
    min_interval = timedelta(hours=12)
    request_delay_seconds = 2.0

    def fetch(self, config: dict, http: PoliteClient) -> list[RawJob]:
        s = get_settings()
        if not (s.adzuna_app_id and s.adzuna_app_key):
            raise SourceError("Adzuna keys not set (ADZUNA_APP_ID, ADZUNA_APP_KEY)")
        country = config.get("country", "es")
        pages = max(1, min(int(config.get("pages", 1)), 5))
        jobs = []
        for page in range(1, pages + 1):
            params = {
                "app_id": s.adzuna_app_id,
                "app_key": s.adzuna_app_key,
                "results_per_page": 50,
                "content-type": "application/json",
            }
            for key in ("what", "where"):
                if config.get(key):
                    params[key] = config[key]
            data = http.get_json(
                f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}", params
            )
            results = data.get("results", [])
            for j in results:
                location = (j.get("location") or {}).get("display_name")
                title = (j.get("title") or "").strip()
                description = (j.get("description") or "").strip()
                jobs.append(
                    RawJob(
                        external_id=str(j["id"]),
                        title=title,
                        company=(j.get("company") or {}).get("display_name") or "Unknown",
                        description=description,
                        url=j.get("redirect_url"),
                        apply_url=j.get("redirect_url"),
                        location=location,
                        country=country.upper()[:2],
                        work_mode=detect_work_mode(title, description),
                        contract_type=(
                            "part_time"
                            if j.get("contract_time") == "part_time"
                            else _CONTRACTS.get(j.get("contract_type") or "")
                        ),
                        posted_at=parse_datetime(j.get("created")),
                        salary_min=int(j["salary_min"]) if j.get("salary_min") else None,
                        salary_max=int(j["salary_max"]) if j.get("salary_max") else None,
                        salary_currency="GBP" if country == "gb" else "EUR",
                    )
                )
            if len(results) < 50:
                break
        return jobs
