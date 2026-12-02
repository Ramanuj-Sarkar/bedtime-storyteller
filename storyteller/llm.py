"""Thin wrapper around the Anthropic SDK.

Everything model-specific lives here, so the pipeline can be tested with a
fake client and the model can be changed in one place.

Claude Haiku 5.5 notes:
- Non-default sampling parameters (temperature, top_p) are rejected, so none are sent.
- Thinking is on by default, so a reply can hold thinking blocks; only text blocks are kept.
- Effort defaults to "medium"; each call sets it explicitly.
"""

from __future__ import annotations

from typing import Protocol, TypeVar

import anthropic
from pydantic import BaseModel

from .env import load_env

MODEL = "claude-haiku-5-5"
MAX_TOKENS = 8000  # thinking counts toward this, so leave room

T = TypeVar("T", bound=BaseModel)


class ModelRefusal(RuntimeError):
    """The model declined the request (stop_reason == "refusal")."""


class LLM(Protocol):
    def complete(self, system: str, user: str, effort: str = "medium") -> str: ...

    def structured(self, system: str, user: str, schema: type[T], effort: str = "medium") -> T: ...


def extract_text(response) -> str:
    """Join the text blocks of a response, skipping thinking blocks."""
    if response.stop_reason == "refusal":
        raise ModelRefusal("The model declined this request.")
    return "".join(block.text for block in response.content if block.type == "text").strip()


class ClaudeLLM:
    def __init__(self, model: str = MODEL, client: anthropic.Anthropic | None = None):
        self.model = model
        if client is None:
            load_env()  # picks up ANTHROPIC_API_KEY from .env unless it is already exported
            client = anthropic.Anthropic(max_retries=3)
        self.client = client

    def complete(self, system: str, user: str, effort: str = "medium") -> str:
        response = self.client.messages.create(
            model=self.model,
            max_tokens=MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": effort},
        )
        return extract_text(response)

    def structured(self, system: str, user: str, schema: type[T], effort: str = "medium") -> T:
        response = self.client.messages.parse(
            model=self.model,
            max_tokens=MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=schema,
            output_config={"effort": effort},
        )
        if response.stop_reason == "refusal":
            raise ModelRefusal("The model declined this request.")
        return response.parsed_output
