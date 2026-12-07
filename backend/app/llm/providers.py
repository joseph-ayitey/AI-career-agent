"""LLM providers behind one interface.

Features never import a provider directly; they go through LLMClient. Adding a real
provider (OpenAI, Anthropic, ...) means adding one class here and one line in
`build_provider`. No feature code changes.
"""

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
        self, *, model: str, system: str, messages: list[Message], max_tokens: int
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
        self, *, model: str, system: str, messages: list[Message], max_tokens: int
    ) -> ProviderResult:
        self.calls.append(list(messages))
        text = self.responder(messages)
        input_tokens = len(system.split()) + sum(len(m.content.split()) for m in messages)
        return ProviderResult(text=text, input_tokens=input_tokens, output_tokens=len(text.split()))


def build_provider(name: str) -> LLMProvider:
    if name == "fake":
        return FakeProvider()
    raise ValueError(f"Unknown LLM provider '{name}'. Add it in app/llm/providers.py.")
