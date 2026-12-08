"""LLM clients. The engine only talks to the LLMClient protocol.

AnthropicLLM is the real one; FakeLLM returns scripted responses so unit
tests never touch the network and can inspect every prompt that was sent.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Protocol

from onsite import config

CallKind = Literal["classifier", "persona", "judge"]

# USD per million tokens: (input, output). Cache reads bill at 0.1x input,
# 5-minute cache writes at 1.25x input.
PRICES: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-5-5": (4.00, 20.00),
}

# Lower effort keeps chat snappy; the judge gets more room to think.
EFFORT: dict[str, str] = {"classifier": "low", "persona": "low", "judge": "medium"}
MAX_TOKENS: dict[str, int] = {"classifier": 2000, "persona": 4000, "judge": 16000}

# Models that support server-side refusal fallback.
FALLBACK_MODELS = {"claude-sonnet-5-5", "claude-opus-5-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(Exception):
    """A call failed in a way the user should hear about (bad key, no network...)."""


@dataclass
class LLMResult:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def cost_usd(self) -> float:
        p_in, p_out = PRICES.get(self.model, (0.0, 0.0))
        return (
            self.input_tokens * p_in
            + self.cache_read_tokens * p_in * 0.1
            + self.cache_write_tokens * p_in * 1.25
            + self.output_tokens * p_out
        ) / 1_000_000

    def json(self) -> Any:
        return json.loads(self.text)


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0

    def add(self, r: LLMResult) -> None:
        self.calls += 1
        self.input_tokens += r.input_tokens + r.cache_read_tokens + r.cache_write_tokens
        self.output_tokens += r.output_tokens
        self.cost_usd += r.cost_usd


System = str | list[dict[str, Any]]


class LLMClient(Protocol):
    usage: Usage

    async def complete(
        self,
        kind: CallKind,
        system: System,
        messages: list[dict[str, Any]],
        json_schema: dict[str, Any] | None = None,
    ) -> LLMResult: ...


def system_text(system: System) -> str:
    if isinstance(system, str):
        return system
    return "\n".join(b.get("text", "") for b in system)


def messages_text(messages: list[dict[str, Any]]) -> str:
    parts = []
    for m in messages:
        c = m["content"]
        parts.append(c if isinstance(c, str) else "\n".join(b.get("text", "") for b in c))
    return "\n".join(parts)


# --------------------------------------------------------------------------- real


class AnthropicLLM:
    def __init__(self, api_key: str | None = None, models: dict[str, str] | None = None):
        import anthropic  # imported lazily so key-free commands never need it

        key = api_key or config.api_key()
        if not key:
            raise LLMError("No API key. Run `onsite doctor` for setup steps.")
        self._anthropic = anthropic
        self.client = anthropic.AsyncAnthropic(api_key=key, max_retries=3)
        self.models = models or {
            "classifier": config.model_classifier(),
            "persona": config.model_persona(),
            "judge": config.model_judge(),
        }
        self.usage = Usage()

    async def complete(self, kind, system, messages, json_schema=None) -> LLMResult:
        a = self._anthropic
        model = self.models[kind]
        output_config: dict[str, Any] = {"effort": EFFORT[kind]}
        if json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": json_schema}
        kwargs: dict[str, Any] = dict(
            model=model, max_tokens=MAX_TOKENS[kind], system=system,
            messages=messages, output_config=output_config,
        )
        try:
            if model in FALLBACK_MODELS:
                # If the model declines (e.g. a false-positive safety refusal),
                # the API retries on a fallback model inside the same call.
                resp = await self.client.beta.messages.create(
                    betas=[FALLBACK_BETA], fallbacks="default", **kwargs
                )
            else:
                resp = await self.client.messages.create(**kwargs)
        except a.AuthenticationError as e:
            raise LLMError("Your API key was rejected. Check it with `onsite doctor`.") from e
        except a.PermissionDeniedError as e:
            raise LLMError(f"This API key can't use {model}.") from e
        except a.NotFoundError as e:
            raise LLMError(f"Model {model!r} not found. Check ONSITE_MODEL_* env vars.") from e
        except a.RateLimitError as e:
            raise LLMError("Rate limited by the API, even after retries. Wait a bit.") from e
        except a.APIStatusError as e:
            if e.status_code == 400 and "credit" in str(e.message).lower():
                raise LLMError("Your API account is out of credit (console.anthropic.com → Billing).") from e
            raise LLMError(f"API error {e.status_code}: {e.message}") from e
        except a.APIConnectionError as e:
            raise LLMError("Couldn't reach the API. Check your internet connection.") from e

        if resp.stop_reason == "refusal":
            raise LLMError("The model declined to answer this turn.")
        text = "".join(b.text for b in resp.content if b.type == "text").strip()
        u = resp.usage
        result = LLMResult(
            text=text,
            model=resp.model or model,
            input_tokens=u.input_tokens or 0,
            output_tokens=u.output_tokens or 0,
            cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
            cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
        )
        self.usage.add(result)
        return result


# --------------------------------------------------------------------------- fake


@dataclass
class FakeCall:
    kind: str
    system: str
    messages: list[dict[str, Any]]
    json_schema: dict[str, Any] | None

    @property
    def prompt(self) -> str:
        """Everything the model would have seen."""
        return self.system + "\n" + messages_text(self.messages)


Script = list[str] | Callable[[FakeCall], str]

FAKE_DEFAULTS = {
    "classifier": '{"triggered": [], "flags": []}',
    "persona": "ok sounds good",
    "judge": "{}",
}


@dataclass
class FakeLLM:
    """Scripted responses per call kind: a list (consumed in order, then the
    default) or a function of the call."""

    scripts: dict[str, Script] = field(default_factory=dict)
    calls: list[FakeCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)

    async def complete(self, kind, system, messages, json_schema=None) -> LLMResult:
        call = FakeCall(kind, system_text(system), messages, json_schema)
        self.calls.append(call)
        script = self.scripts.get(kind)
        if callable(script):
            text = script(call)
        elif script:
            text = script.pop(0)
        else:
            text = FAKE_DEFAULTS[kind]
        result = LLMResult(text=text, model="fake")
        self.usage.add(result)
        return result

    def calls_of(self, kind: str) -> list[FakeCall]:
        return [c for c in self.calls if c.kind == kind]
