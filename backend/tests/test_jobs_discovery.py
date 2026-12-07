"""F2: adapters, normalising, dedupe, stale jobs, manual add."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.jobs.adapters import ADAPTERS, PoliteClient, RawJob
from app.jobs.ingest import run_source, upsert_raw_job, visible_jobs_filter
from app.jobs.normalise import dedupe_key, detect_language, html_to_text
from app.models import Job, JobLink, JobSource
from app.services.job_import import parse_ats_url

FIXTURES = Path(__file__).parent / "fixtures" / "job_feeds"


def client_for(routes: dict[str, object], seen: list | None = None) -> PoliteClient:
    """A PoliteClient whose requests are answered from fixtures, never the network."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(str(request.url))
        for prefix, body in routes.items():
            if str(request.url).startswith(prefix):
                return httpx.Response(200, json=body)
        return httpx.Response(404)

    return PoliteClient(0, httpx.Client(transport=httpx.MockTransport(handler)))


def fixture(name: str):
    return json.loads((FIXTURES / name).read_text())


# --- Adapters -----------------------------------------------------------------------


def test_greenhouse_adapter_reads_public_board():
    http = client_for(
        {"https://boards-api.greenhouse.io/v1/boards/typeform/jobs": fixture("greenhouse.json")}
    )
    jobs = ADAPTERS["greenhouse"].fetch({"board_token": "typeform"}, http)
    assert len(jobs) == 2
    j = jobs[0]
    assert j.title and j.company == "Typeform" and j.url.startswith("https://")
    assert "<" not in j.description and "&lt;" not in j.description  # HTML removed
    assert j.posted_at is not None


def test_lever_adapter_reads_postings():
    http = client_for({"https://api.lever.co/v0/postings/spotify": fixture("lever.json")})
    jobs = ADAPTERS["lever"].fetch({"site": "spotify", "company": "Spotify"}, http)
    assert len(jobs) == 2
    assert jobs[0].company == "Spotify"
    assert jobs[0].work_mode in ("hybrid", "remote", "onsite", None)
    assert jobs[0].apply_url.endswith("/apply")


def test_ashby_adapter_reads_job_board():
    http = client_for(
        {"https://api.ashbyhq.com/posting-api/job-board/ashby": fixture("ashby.json")}
    )
    jobs = ADAPTERS["ashby"].fetch({"board": "ashby", "company": "Ashby"}, http)
    assert len(jobs) == 2
    assert jobs[0].contract_type == "permanent"
    assert jobs[0].work_mode == "remote"


def test_every_adapter_records_terms_and_limits():
    for adapter in ADAPTERS.values():
        assert adapter.terms
        assert adapter.min_interval is not None
        assert adapter.request_delay_seconds >= 0


def test_adzuna_without_keys_fails_clearly(db):
    source = JobSource(id="adzuna:test", kind="adzuna", name="Adzuna", config={}, enabled=True)
    db.add(source)
    db.commit()
    result = run_source(db, source, http=client_for({}), force=True)
    assert "keys not set" in result["error"]
    assert "keys not set" in db.get(JobSource, "adzuna:test").last_error


# --- Normalising and dedupe ---------------------------------------------------------


def test_html_to_text_handles_double_escaped_html():
    assert html_to_text(
        "&lt;p&gt;Hello &amp;amp; welcome&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Python&lt;/li&gt;&lt;/ul&gt;"
    ) == ("Hello & welcome\n\n- Python")


def test_dedupe_key_ignores_order_case_and_markers():
    a = dedupe_key("Finlytics S.L.", "Data Analyst (m/f/d)", "Barcelona, Spain")
    b = dedupe_key("finlytics", "analyst data", "Barcelona")
    assert a == b
    assert a != dedupe_key("finlytics", "Data Analyst", "Madrid")


def test_detect_language():
    assert detect_language("Buscamos una persona con experiencia para nuestro equipo") == "es"
    assert detect_language("We are looking for someone with experience to join our team") == "en"


def raw(ext: str, title="Data Analyst", company="Finlytics", location="Barcelona", **kw) -> RawJob:
    return RawJob(
        external_id=ext,
        title=title,
        company=company,
        location=location,
        description="Do data.",
        **kw,
    )


def test_duplicates_merge_and_keep_every_source_link(db):
    now = datetime.now(UTC)
    job1, o1 = upsert_raw_job(db, "greenhouse:a", raw("1"), now)
    job2, o2 = upsert_raw_job(
        db, "adzuna:b", raw("x9", title="Data Analyst (m/f/d)", company="Finlytics S.L."), now
    )
    db.commit()
    assert (o1, o2) == ("new", "merged")
    assert job1.id == job2.id
    links = db.scalars(select(JobLink).where(JobLink.job_id == job1.id)).all()
    assert {lk.source_id for lk in links} == {"greenhouse:a", "adzuna:b"}


def test_source_run_respects_interval_and_switch(db):
    source = JobSource(id="demo:jobs", kind="demo", name="Demo", config={}, enabled=True)
    db.add(source)
    db.commit()
    first = run_source(db, source, force=True)
    assert first["new"] >= 10
    # Greenhouse-style interval: a second run too soon is skipped.
    source.kind = "greenhouse"
    source.last_run_at = datetime.now(UTC)
    assert "too soon" in run_source(db, source)["skipped"]
    source.enabled = False
    assert run_source(db, source, force=True)["skipped"] == "disabled"


def test_jobs_that_disappear_or_are_old_are_hidden(db, demo_jobs):
    visible = db.scalars(select(Job).where(*visible_jobs_filter())).all()
    titles = {j.title for j in visible}
    assert "Warehouse Operative" not in titles  # posted 120 days ago: stale
    assert "Data Analyst" in titles

    # The source stops listing everything: jobs only it had are closed.
    source = db.get(JobSource, "demo:jobs")

    class Empty:
        kind, terms, min_interval, request_delay_seconds = "empty", "", timedelta(0), 0

        def fetch(self, config, http):
            return [raw("other")]

    ADAPTERS["empty"] = Empty()
    try:
        source.kind = "empty"
        result = run_source(db, source, force=True)
    finally:
        ADAPTERS.pop("empty")
    assert result["closed"] >= 10
    assert not db.scalars(
        select(Job).where(
            *visible_jobs_filter(), Job.title == "Data Analyst", Job.company == "Finlytics (demo)"
        )
    ).all()


def test_jobs_api_lists_sources(client, signed_up):
    resp = client.get("/jobs/sources")
    assert resp.status_code == 200
    ids = {s["id"] for s in resp.json()}
    assert "greenhouse:typeform" in ids


# --- Manual add ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://job-boards.greenhouse.io/typeform/jobs/8184931",
            ("greenhouse", "typeform", "8184931"),
        ),
        ("https://boards.greenhouse.io/acme/jobs/123", ("greenhouse", "acme", "123")),
        (
            "https://jobs.lever.co/spotify/a7434f24-4a92-4771-9a5e-82d3f73da02f",
            ("lever", "spotify", "a7434f24-4a92-4771-9a5e-82d3f73da02f"),
        ),
        ("https://www.linkedin.com/jobs/view/123", None),
        ("https://example.org/careers/1", None),
    ],
)
def test_parse_ats_url(url, expected):
    assert parse_ats_url(url) == expected


PASTED = """Junior Data Assistant
Company: Harbour Analytics
Barcelona, hybrid

We are looking for a junior data assistant to join our team.
Requirements:
- Excel (essential)
- Spanish C1
"""


def _wait_import(client, import_id):
    return client.get(f"/jobs/import/{import_id}").json()


def test_pasted_job_is_parsed_private_and_scored(client, profile, queue):
    resp = client.post("/jobs/import", json={"text": PASTED, "url": "https://example.org/jobs/7"})
    assert resp.status_code == 202, resp.text
    status = _wait_import(client, resp.json()["id"])
    assert status["status"] == "done", status
    job = client.get(f"/jobs/{status['job_id']}").json()
    assert job["title"] == "Junior Data Assistant"
    assert job["company"] == "Harbour Analytics"
    assert job["manual"] is True
    assert job["links"][0]["url"] == "https://example.org/jobs/7"
    # Scored straight away.
    matches = client.get("/jobs/matches").json()["matches"]
    assert any(m["job"]["id"] == job["id"] and m["score"] is not None for m in matches)

    # Another candidate cannot see it.
    client.post("/auth/logout")
    client.post(
        "/auth/signup",
        json={"email": "other@example.org", "password": "x" * 12, "accept_terms": True},
    )
    assert client.get(f"/jobs/{job['id']}").status_code == 404


def test_unknown_link_is_never_fetched(client, signed_up, queue):
    seen: list[str] = []
    queue.http = client_for({}, seen)
    resp = client.post("/jobs/import", json={"url": "https://www.example-jobs.com/job/55"})
    status = _wait_import(client, resp.json()["id"])
    assert status == {**status, "status": "failed", "error": "paste_text"}
    assert seen == []  # no scraping


def test_ats_link_is_read_through_the_board_api(client, signed_up, queue):
    data = fixture("greenhouse.json")
    first_id = str(data["jobs"][0]["id"])
    queue.http = client_for({"https://boards-api.greenhouse.io/v1/boards/typeform/jobs": data})
    resp = client.post(
        "/jobs/import", json={"url": f"https://job-boards.greenhouse.io/typeform/jobs/{first_id}"}
    )
    status = _wait_import(client, resp.json()["id"])
    assert status["status"] == "done", status
    job = client.get(f"/jobs/{status['job_id']}").json()
    assert job["company"] == "Typeform"
    assert job["manual"] is False  # a public listing, shared


def test_import_needs_text_or_link(client, signed_up, queue):
    assert client.post("/jobs/import", json={}).status_code == 422
    assert client.post("/jobs/import", json={"url": "ftp://x"}).status_code == 422
