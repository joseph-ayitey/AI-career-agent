"""The one door every LLM call goes through.

It handles:
- prompt identity: every call names a prompt id and version, so we can trace outputs
  back to the exact prompt that produced them;
- structured output: pass a Pydantic model and the reply is parsed and validated,
  with retries that show the model its own validation error;
- cost logging: every attempt is written to the audit log with tokens and cost.
"""

import json
import uuid
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from typing import TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.llm.pricing import Pricing
from app.llm.providers import LLMProvider, Message, build_provider

T = TypeVar("T", bound=BaseModel)


class LLMOutputError(Exception):
    """The model did not return valid output after all retries."""


@dataclass
class LLMResponse[T: BaseModel]:
    text: str
    parsed: T | None
    attempts: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal | None


def _extract_json(text: str) -> str:
    """Accept a bare JSON object or one wrapped in a ```json fence."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[1] if "\n" in stripped else ""
        stripped = stripped.rsplit("```", 1)[0]
    return stripped.strip()


class LLMClient:
    def __init__(self, provider: LLMProvider, pricing: Pricing) -> None:
        self.provider = provider
        self.pricing = pricing

    def complete(
        self,
        db: Session,
        *,
        prompt_id: str,
        prompt_version: int,
        model: str,
        system: str,
        user_message: str,
        user_id: uuid.UUID | None = None,
        schema: type[T] | None = None,
        max_tokens: int = 1024,
        max_retries: int = 2,
    ) -> LLMResponse[T]:
        if schema is not None:
            system = (
                f"{system}\n\nReply with a single JSON object matching this JSON schema, "
                f"and nothing else:\n{json.dumps(schema.model_json_schema())}"
            )

        messages = [Message("user", user_message)]
        total_in = total_out = 0
        total_cost: Decimal | None = Decimal(0)

        for attempt in range(1, max_retries + 2):
            result = self.provider.complete(
                model=model,
                system=system,
                messages=messages,
                max_tokens=max_tokens,
                prompt_id=prompt_id,
            )
            cost = self.pricing.cost(model, result.input_tokens, result.output_tokens)
            total_in += result.input_tokens
            total_out += result.output_tokens
            total_cost = None if cost is None or total_cost is None else total_cost + cost

            parsed, error = None, None
            if schema is not None:
                try:
                    parsed = schema.model_validate_json(_extract_json(result.text))
                except ValidationError as exc:
                    error = exc

            # Log ids and outcomes only: never prompt or reply text (may hold personal data).
            audit.record(
                db,
                "llm.call",
                user_id=user_id,
                details={
                    "prompt_id": prompt_id,
                    "prompt_version": prompt_version,
                    "provider": self.provider.name,
                    "attempt": attempt,
                    "valid": error is None,
                },
                llm_model=model,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                cost_usd=cost,
            )
            db.commit()

            if error is None:
                return LLMResponse(
                    text=result.text,
                    parsed=parsed,
                    attempts=attempt,
                    input_tokens=total_in,
                    output_tokens=total_out,
                    cost_usd=total_cost,
                )

            messages += [
                Message("assistant", result.text),
                Message(
                    "user",
                    "That reply was not valid. Fix these errors and reply with the JSON "
                    f"object only:\n{error}",
                ),
            ]

        raise LLMOutputError(
            f"Prompt {prompt_id} v{prompt_version} gave invalid output after {attempt} attempts"
        )


@lru_cache
def get_llm_client() -> LLMClient:
    s = get_settings()
    return LLMClient(
        build_provider(s.llm_provider, effort=s.llm_effort), Pricing.from_file(s.llm_pricing_file)
    )
