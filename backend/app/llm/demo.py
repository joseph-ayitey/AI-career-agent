"""Demo mode: lets someone click through the whole app without an API key.

Turn it on with LLM_PROVIDER=demo. Nothing is sent to any AI service and nothing is
billed. CV reading always returns the same invented example profile, whatever file was
uploaded, so the upload, review and confirm screens can be tested end to end. Every
organisation name says "(demo)", so demo facts stay recognisable even after the
setting is switched off. The other AI tasks (job parsing, matching, documents, claim
check, screening answers, email sorting and replies) use simple rules in demo_tasks.py.

Never use this in production: the facts do not come from the candidate's CV.
"""

import json
import time

from app.llm.demo_tasks import RESPONDERS
from app.llm.providers import LLMNotConfiguredError, Message, ProviderResult

DEMO_DELAY_SECONDS = 2.0  # long enough to see the "reading your CV" step

# Invented person; no protected-status details, so nothing is dropped by the filter.
DEMO_CV_EXTRACTION = {
    "roles": [
        {
            "title": "Warehouse Team Lead",
            "organisation": "Example Logistics (demo)",
            "start_date": "2022-03",
            "end_date": None,
            "is_current": True,
            "description": "Lead a team of six on the morning shift: picking, packing, dispatch.",
            "achievements": [
                "Cut picking errors by a third by introducing a double-check at packing",
                "Trained four new starters on the stock system",
            ],
        },
        {
            "title": "Warehouse Operative",
            "organisation": "Example Logistics (demo)",
            "start_date": "2020-06",
            "end_date": "2022-02",
            "is_current": False,
            "description": "Picking and packing orders, stock counts, forklift driving.",
            "achievements": [],
        },
        {
            "title": "Café Assistant",
            "organisation": "Sample Café (demo)",
            "start_date": "2018",
            "end_date": "2020",
            "is_current": False,
            "description": "Served customers, handled the till, opened and closed the shop.",
            "achievements": ["Employee of the month, twice"],
        },
    ],
    "education": [
        {
            "qualification": "Web development bootcamp",
            "institution": "Example Coding School (demo)",
            "start_date": "2023-09",
            "end_date": "2024-03",
            "description": "HTML, CSS, JavaScript and React; final group project.",
        },
        {
            "qualification": "Secondary school certificate",
            "institution": "Example Secondary School (demo)",
            "start_date": None,
            "end_date": "2017",
            "description": None,
        },
    ],
    "skills": [
        "Team leadership",
        "Stock management",
        "Forklift driving",
        "Customer service",
        "JavaScript",
        "React",
    ],
    "certifications": [
        {"name": "Forklift licence", "issuer": "Example Training Centre (demo)", "date": "2020"},
        {"name": "Food handling certificate", "issuer": None, "date": "2018"},
    ],
    "languages": [
        {"language": "Spanish", "level": "C1"},
        {"language": "English", "level": "B2"},
        {"language": "Arabic", "level": "native"},
    ],
    "other_achievements": ["Volunteer football coach for a youth team (demo)"],
}


class DemoProvider:
    name = "demo"

    def __init__(self, delay_seconds: float = DEMO_DELAY_SECONDS) -> None:
        self.delay_seconds = delay_seconds

    def complete(
        self,
        *,
        model: str,
        system: str,
        messages: list[Message],
        max_tokens: int,
        prompt_id: str = "",
    ) -> ProviderResult:
        first = messages[0].content if messages else ""
        if prompt_id == "cv.extract" or first.lstrip().startswith("<cv>"):
            time.sleep(self.delay_seconds)
            data = DEMO_CV_EXTRACTION
        elif prompt_id in RESPONDERS:
            time.sleep(min(self.delay_seconds, 0.5))
            data = RESPONDERS[prompt_id](first)
        else:
            raise LLMNotConfiguredError(f"Demo mode has no stand-in for '{prompt_id}'.")
        # Zero tokens: nothing was used, so the audit log shows no cost.
        return ProviderResult(
            text=json.dumps(data, ensure_ascii=False), input_tokens=0, output_tokens=0
        )
