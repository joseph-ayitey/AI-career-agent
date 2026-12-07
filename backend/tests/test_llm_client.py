from decimal import Decimal

import pytest
from pydantic import BaseModel
from sqlalchemy import select

from app.llm.client import LLMClient, LLMOutputError
from app.llm.pricing import Pricing
from app.llm.providers import FakeProvider
from app.models import AuditLog


class Skill(BaseModel):
    name: str
    years: int


PRICING = Pricing({"test-model": {"input_per_mtok": 2.0, "output_per_mtok": 10.0}})


def _call(client, db, **kw):
    return client.complete(
        db,
        prompt_id="test.extract_skill",
        prompt_version=1,
        model=kw.pop("model", "test-model"),
        system="Extract the skill.",
        user_message="Five years of Python.",
        **kw,
    )


def test_plain_text_call_is_logged_with_cost(db):
    provider = FakeProvider(lambda m: "one two three")
    resp = _call(LLMClient(provider, PRICING), db)

    assert resp.text == "one two three"
    assert resp.attempts == 1
    row = db.scalars(select(AuditLog)).one()
    assert row.action == "llm.call"
    assert row.llm_model == "test-model"
    assert row.output_tokens == 3
    expected = (Decimal(row.input_tokens) * 2 + Decimal(3) * 10) / Decimal(1_000_000)
    assert row.cost_usd == expected.quantize(Decimal("0.000001"))
    # Prompt and reply text must never be logged.
    assert "Python" not in str(row.details)


def test_structured_output_parsed(db):
    provider = FakeProvider(lambda m: '```json\n{"name": "Python", "years": 5}\n```')
    resp = _call(LLMClient(provider, PRICING), db, schema=Skill)
    assert resp.parsed == Skill(name="Python", years=5)


def test_invalid_output_is_retried_with_the_error(db):
    replies = iter(['{"name": "Python"}', '{"name": "Python", "years": 5}'])
    provider = FakeProvider(lambda m: next(replies))
    resp = _call(LLMClient(provider, PRICING), db, schema=Skill)

    assert resp.attempts == 2
    assert resp.parsed.years == 5
    # The retry shows the model its previous reply and the validation error.
    retry_messages = provider.calls[1]
    assert retry_messages[-1].role == "user"
    assert "years" in retry_messages[-1].content
    logged = db.scalars(select(AuditLog).order_by(AuditLog.id)).all()
    assert [r.details["valid"] for r in logged] == [False, True]


def test_gives_up_after_max_retries(db):
    provider = FakeProvider(lambda m: "not json")
    with pytest.raises(LLMOutputError):
        _call(LLMClient(provider, PRICING), db, schema=Skill, max_retries=1)
    assert len(db.scalars(select(AuditLog)).all()) == 2


def test_unknown_model_logs_null_cost(db):
    provider = FakeProvider(lambda m: "ok")
    resp = _call(LLMClient(provider, PRICING), db, model="unpriced-model")
    assert resp.cost_usd is None
    assert db.scalars(select(AuditLog)).one().cost_usd is None
