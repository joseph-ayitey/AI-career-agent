"""LLM providers behind one interface.

Features never import a provider directly; they go through LLMClient. Adding a real
provider (OpenAI, Anthropic, ...) means adding one class here and one line in
`build_provider`. No feature code changes.
"""

import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Message:
    role: str  # "user" or "assistant"
    content: str


@dataclass(frozen=True)
class ProviderResult:
    text: str
    input_tokens: int
    output_tokens: int


class LLMProvider(Protocol):
    name: str

    def complete(
        self,
        *,
        model: str,
        system: str,
        messages: list[Message],
        max_tokens: int,
        prompt_id: str = "",
    ) -> ProviderResult: ...


class FakeProvider:
    """Deterministic provider for tests and local development without an API key.

    Pass `responder` to script replies; by default it echoes the last message.
    Token counts are rough word counts so cost logging can be exercised.
    """

    name = "fake"

    def __init__(self, responder: Callable[[list[Message]], str] | None = None) -> None:
        self.responder = responder or (lambda messages: messages[-1].content)
        self.calls: list[list[Message]] = []

    def complete(
        self,
        *,
        model: str,
        system: str,
        messages: list[Message],
        max_tokens: int,
        prompt_id: str = "",
    ) -> ProviderResult:
        self.calls.append(list(messages))
        text = self.responder(messages)
        input_tokens = len(system.split()) + sum(len(m.content.split()) for m in messages)
        return ProviderResult(text=text, input_tokens=input_tokens, output_tokens=len(text.split()))


class LLMRefusalError(Exception):
    """The model declined the request (stop_reason "refusal")."""


class LLMNotConfiguredError(Exception):
    """No valid credentials for the provider (missing or rejected API key)."""


class LLMUnavailableError(Exception):
    """The provider could not be reached or was overloaded, after the SDK's own retries."""


class AnthropicProvider:
    """Claude via the official Anthropic SDK.

    Credentials come from the environment (ANTHROPIC_API_KEY). Server-side refusal
    fallbacks are on: if the model declines on policy grounds, the API retries the
    same request on a fallback model it picks, inside the same call.
    """

    name = "anthropic"

    def __init__(self, effort: str = "medium") -> None:
        import anthropic  # imported here so tests and the fake provider never need it

        self.client = anthropic.Anthropic()
        self.effort = effort

    def complete(
        self,
        *,
        model: str,
        system: str,
        messages: list[Message],
        max_tokens: int,
        prompt_id: str = "",
    ) -> ProviderResult:
        import anthropic

        if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
            raise LLMNotConfiguredError("ANTHROPIC_API_KEY is not set")
        try:
            response = self.client.beta.messages.create(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": m.role, "content": m.content} for m in messages],
                output_config={"effort": self.effort},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            raise LLMNotConfiguredError(str(exc)) from exc
        except (anthropic.RateLimitError, anthropic.APIConnectionError) as exc:
            raise LLMUnavailableError(str(exc)) from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500:
                raise LLMUnavailableError(str(exc)) from exc
            raise
        if response.stop_reason == "refusal":
            category = getattr(response.stop_details, "category", None)
            raise LLMRefusalError(f"Model declined the request (category: {category})")
        # Thinking and fallback blocks may come back too; only text is the reply.
        text = "".join(block.text for block in response.content if block.type == "text")
        return ProviderResult(
            text=text,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )


def build_provider(name: str, effort: str = "medium") -> LLMProvider:
    if name == "fake":
        return FakeProvider()
    if name == "anthropic":
        return AnthropicProvider(effort=effort)
    if name == "demo":
        from app.llm.demo import DemoProvider  # imported here: demo.py imports this module

        return DemoProvider()
    raise ValueError(f"Unknown LLM provider '{name}'. Add it in app/llm/providers.py.")
