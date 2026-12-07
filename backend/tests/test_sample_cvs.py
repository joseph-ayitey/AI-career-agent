"""The 20 synthetic milestone-2 CVs must always open and yield text (no LLM involved)."""

import json
from pathlib import Path

import pytest

from app.cv_text import detect_type, extract_text

SAMPLES = Path(__file__).resolve().parent.parent / "sample_cvs"
EXPECTED = json.loads((SAMPLES / "expected.json").read_text())


def test_there_are_20_sample_cvs_in_two_languages():
    assert len(EXPECTED) == 20
    assert sum(1 for s in EXPECTED.values() if s["language"] == "en") == 10
    assert sum(1 for s in EXPECTED.values() if s["language"] == "es") == 10


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_sample_cv_text_extracts(name):
    data = (SAMPLES / name).read_bytes()
    file_type = detect_type(data)
    assert file_type == name.rsplit(".", 1)[1]
    text = extract_text(data, file_type)
    # Every expected role title is in the text, so a good model can find it.
    for role in EXPECTED[name]["expect_roles"]:
        assert role.split(" (")[0] in text, f"{role!r} missing from {name}"
