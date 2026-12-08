"""Persona reply generation (SPEC 6.2 step 3)."""

from __future__ import annotations

import re

from onsite.engine import mood, prompts
from onsite.engine.prompts import Turn
from onsite.llm import LLMClient
from onsite.models import Company, Persona


# Pictographic emoji (not symbols like ✓ or →), plus the joiners/variation selectors
# that glue multi-part emoji together.
EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u26FF\u2705\u2728\u274C\u2764\u2B50\u2B55\u200D\uFE0F]+"
)
EMOJI_GAP = 2  # an emoji at most once every this many + 1 messages


def has_emoji(text: str) -> bool:
    return bool(EMOJI.search(text))


def throttle_emoji(text: str, recent_customer: list[str]) -> str:
    """Models ignore "use emoji sparingly"; enforce it: no emoji if one was used lately."""
    if not any(has_emoji(t) for t in recent_customer[-EMOJI_GAP:]):
        return text
    # An emoji often ends a sentence ("sounds good 🙏 Next..."): keep the full stop.
    text = re.sub(r"(\w)\s*" + EMOJI.pattern + r"\s+(?=[A-Z])", r"\1. ", text)
    text = re.sub(r"(\w)\s*" + EMOJI.pattern + r"\s+(?=[a-z])", r"\1, ", text)
    text = EMOJI.sub("", text)
    return re.sub(r"[ \t]{2,}", " ", text).replace(" .", ".").replace(" ,", ",").strip()


def clean_reply(text: str, persona: Persona) -> str:
    """Strip artifacts models sometimes add: a name prefix, timestamps, wrapping quotes."""
    text = text.strip()
    text = re.sub(r"^\[\d+:\d\d\]\s*", "", text)
    for name in {persona.first_name, persona.name}:
        if text.lower().startswith(name.lower() + ":"):
            text = text[len(name) + 1:].strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return text


class Responder:
    def __init__(self, llm: LLMClient, persona: Persona, company: Company):
        self.llm = llm
        self.persona = persona
        self.identity = prompts.responder_identity(persona, company)

    async def reply(
        self,
        known_facts: list[str],
        transcript: list[Turn],
        mood_value: int,
        minutes_left: float,
        newly_revealed: list[str] | None = None,
        withheld_topics: list[str] | None = None,
        instruction: str | None = None,
    ) -> str:
        situation = prompts.responder_situation(
            self.persona, known_facts, mood_value, mood.tone(mood_value), minutes_left,
            newly_revealed or [], withheld_topics or [], instruction,
        )
        system = [
            # Stable across the session, so it can be served from the prompt cache.
            {"type": "text", "text": self.identity, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": situation},
        ]
        user = prompts.responder_user(transcript, self.persona, proactive=instruction is not None)
        result = await self.llm.complete(
            "persona", system=system, messages=[{"role": "user", "content": user}]
        )
        recent = [t.text for t in transcript if t.speaker == "customer"]
        return throttle_emoji(clean_reply(result.text, self.persona), recent)
