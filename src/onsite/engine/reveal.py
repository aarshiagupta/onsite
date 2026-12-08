"""Hidden-requirement classifier (SPEC 6.2 step 1-2)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from onsite.engine import prompts
from onsite.engine.prompts import Turn
from onsite.llm import LLMClient, LLMError
from onsite.models import HiddenRequirement, RevealPolicy

REVEAL_THRESHOLD = 0.6


@dataclass
class Triggered:
    id: str
    confidence: float
    justified: bool


@dataclass
class Classification:
    triggered: list[Triggered] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    error: str | None = None


def parse(text: str, allowed_ids: set[str]) -> Classification:
    """Lenient parse: unknown ids and flags are dropped, confidence is clamped."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        return Classification(error=f"bad JSON: {e}")
    if not isinstance(data, dict):
        return Classification(error="not an object")
    seen: dict[str, Triggered] = {}
    for item in data.get("triggered") or []:
        if not isinstance(item, dict) or item.get("id") not in allowed_ids:
            continue
        try:
            conf = min(max(float(item.get("confidence", 0)), 0.0), 1.0)
        except (TypeError, ValueError):
            continue
        t = Triggered(item["id"], conf, bool(item.get("justified", False)))
        if t.id not in seen or t.confidence > seen[t.id].confidence:
            seen[t.id] = t
    flags = [f for f in data.get("flags") or [] if f in prompts.CLASSIFIER_FLAGS]
    return Classification(list(seen.values()), list(dict.fromkeys(flags)))


def decide(
    c: Classification, policy: RevealPolicy, threshold: float = REVEAL_THRESHOLD
) -> tuple[list[str], list[str]]:
    """Return (ids to reveal, ids asked about but withheld pending a reason)."""
    reveal, withheld = [], []
    for t in c.triggered:
        if t.confidence < threshold:
            continue
        if policy == "on_ask" or t.justified:
            reveal.append(t.id)
        else:
            withheld.append(t.id)
    return reveal, withheld


class RevealClassifier:
    def __init__(self, llm: LLMClient):
        self.llm = llm

    async def classify(
        self,
        recent: list[Turn],
        message: str,
        unrevealed: list[HiddenRequirement],
        customer_name: str,
        awaiting_reason: list[str] | None = None,
    ) -> Classification:
        # Only id, topic and reveal_when go to the model. Never the detail.
        waiting = set(awaiting_reason or [])
        topics = []
        for r in unrevealed:
            t = {"id": r.id, "topic": r.topic, "asking_means": r.reveal_when.strip()}
            if r.id in waiting:
                t["awaiting_reason"] = True
            topics.append(t)
        ids = [r.id for r in unrevealed]
        try:
            result = await self.llm.complete(
                "classifier",
                system=prompts.classifier_system(),
                messages=[{"role": "user", "content": prompts.classifier_user(
                    recent, message, topics, customer_name)}],
                json_schema=prompts.classifier_schema(ids),
            )
        except LLMError as e:
            return Classification(error=str(e))
        return parse(result.text, set(ids))


ACKS = {"thanks", "thank you", "ok", "okay", "got it", "cool", "sounds good", "sure", "great"}


def sanity_flags(flags: list[str], message: str) -> list[str]:
    """Drop flags the classifier tends to over-apply, using rules it can't argue with.

    A message made only of questions isn't a status update, and a question is
    never "vague". A bare acknowledgement isn't an update either.
    """
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n+", message) if x.strip()]
    only_questions = bool(sentences) and all(x.endswith("?") for x in sentences)
    bare_ack = message.strip(" .!").lower() in ACKS
    out = []
    for f in flags:
        if f == "clear_update" and (only_questions or bare_ack):
            continue
        if f == "vague" and only_questions:
            continue
        out.append(f)
    return out
