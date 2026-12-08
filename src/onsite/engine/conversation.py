"""The turn pipeline (SPEC 6.2): classify -> update state -> respond -> log.

Both the user's messages and the director's proactive messages go through one
Conversation, which owns the session state and writes every event.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from onsite import events
from onsite.clock import Clock, SystemClock
from onsite.engine import mood, reactions
from onsite.engine.prompts import Turn
from onsite.engine.responder import Responder
from onsite.engine.reveal import Classification, RevealClassifier, decide, sanity_flags
from onsite.llm import LLMClient
from onsite.models import Persona, Scenario
from onsite.session import Session

RECENT_TURNS = 6
Sleep = Callable[[float], Awaitable[None]]


def typing_delay(text: str) -> float:
    """How long a person would take to type this (SPEC 6.2 step 4)."""
    return min(1.5 + len(text) / 45, 7.0)


@dataclass
class MoodChange:
    old: int
    new: int
    reason: str


@dataclass
class TurnResult:
    reply: str
    revealed: list[str] = field(default_factory=list)
    withheld: list[str] = field(default_factory=list)
    mood_changes: list[MoodChange] = field(default_factory=list)
    classification: Classification | None = None


class Conversation:
    def __init__(
        self,
        session: Session,
        scenario: Scenario,
        persona: Persona,
        llm: LLMClient,
        clock: Clock | None = None,
        sleep: Sleep | None = None,
    ):
        self.session = session
        self.state = session.state
        self.scenario = scenario
        self.persona = persona
        self.llm = llm
        self.clock = clock or SystemClock()
        self.sleep = sleep or asyncio.sleep
        self.classifier = RevealClassifier(llm)
        self.responder = Responder(llm, persona, scenario.company)
        self.transcript: list[Turn] = self._load_transcript()
        # One customer message at a time, whether replying or proactive.
        self.lock = asyncio.Lock()
        # UI hook: called with True when the customer starts "typing", False when done.
        self.on_typing: Callable[[bool], None] = lambda typing: None

    # ------------------------------------------------------------------ state

    def _load_transcript(self) -> list[Turn]:
        turns = []
        for e in events.read_all(self.session.dir):
            if e.type == "user_message":
                turns.append(Turn("user", e.data.get("text", ""), e.minute))
            elif e.type == "customer_message":
                turns.append(Turn("customer", e.data.get("text", ""), e.minute))
        return turns

    def minute(self) -> float:
        return self.state.minutes_elapsed(self.clock.now())

    def minutes_left(self) -> float:
        return self.state.minutes_left(self.clock.now())

    def log(self, type: str, **data) -> events.Event:
        return events.log(self.session.dir, type, self.minute(), **data)

    def known_facts(self) -> list[str]:
        """Everything the customer is allowed to state. The leak boundary:
        unrevealed requirement details never get past this function."""
        s, st = self.scenario, self.state
        facts = list(s.public_facts)
        facts += [r.detail for r in s.hidden_requirements if r.id in st.revealed]
        facts += [c.detail for c in s.curveballs if c.id in st.fired_curveballs]
        return facts

    def change_mood(self, delta: int, reason: str) -> MoodChange | None:
        old = self.state.mood
        new = mood.clamp(old + delta)
        if new == old:
            return None
        self.state.mood = new
        self.log("mood_changed", **{"from": old, "to": new, "reason": reason})
        return MoodChange(old, new, reason)

    @property
    def found(self) -> int:
        return len(self.state.revealed)

    @property
    def has_started(self) -> bool:
        return any(t.speaker == "customer" for t in self.transcript)

    # ------------------------------------------------------------------ turns

    async def _say(self, reply_coro, proactive: bool, reason: str, started: float,
                   extra: dict | None = None) -> str:
        self.on_typing(True)
        try:
            reply = await reply_coro
            # Generating the reply already took a while; only wait out the rest.
            await self.sleep(max(0.0, typing_delay(reply) - (time.monotonic() - started)))
        finally:
            self.on_typing(False)
        self.transcript.append(Turn("customer", reply, self.minute()))
        self.log("customer_message", text=reply, proactive=proactive, reason=reason,
                 **(extra or {}))
        if proactive:
            self.state.last_proactive_at = self.clock.now()
        self.session.save()
        return reply

    async def handle_user_message(self, text: str) -> TurnResult:
        text = text.strip()
        async with self.lock:
            started = time.monotonic()
            st = self.state
            recent = self.transcript[-RECENT_TURNS:]
            self.transcript.append(Turn("user", text, self.minute()))
            self.log("user_message", text=text)
            st.last_user_message_minute = round(self.minute(), 2)

            unrevealed = [r for r in self.scenario.hidden_requirements if r.id not in st.revealed]
            c = await self.classifier.classify(recent, text, unrevealed, self.persona.first_name,
                                               awaiting_reason=st.withheld)
            c.flags = sanity_flags(c.flags, text)
            reveal, withheld = decide(c, self.persona.reveal_policy)

            for rid in reveal:
                st.revealed.append(rid)
                if rid in st.withheld:
                    st.withheld.remove(rid)
                self.log("requirement_revealed", id=rid)
            for rid in withheld:
                if rid not in st.withheld:
                    st.withheld.append(rid)
                self.log("requirement_withheld", id=rid)

            changes = [ch for d, why in mood.flag_effects(c.flags, self.persona)
                       if (ch := self.change_mood(d, why))]
            self.session.save()

            reply = await self._say(
                self.responder.reply(
                    self.known_facts(), self.transcript, st.mood, self.minutes_left(),
                    newly_revealed=[self.scenario.requirement(r).detail for r in reveal],
                    withheld_topics=[self.scenario.requirement(r).topic for r in withheld],
                ),
                proactive=False, reason="reply", started=started,
                extra={"flags": c.flags},  # how the user's message read, for scoring
            )
            return TurnResult(reply, reveal, withheld, changes, c)

    async def say_proactively(self, instruction: str, reason: str) -> str:
        """The customer messages first: opening, curveballs, pings (director)."""
        async with self.lock:
            started = time.monotonic()
            return await self._say(
                self.responder.reply(
                    self.known_facts(), self.transcript, self.state.mood,
                    self.minutes_left(), instruction=instruction,
                ),
                proactive=True, reason=reason, started=started,
            )

    async def react_to_demo(self, data: dict) -> str:
        """A demo_result arrived (from `onsite demo` in the other pane)."""
        st = self.state
        st.demos_run += 1
        st.last_demo = data
        total = int(data.get("passed", 0)) + int(data.get("failed", 0))
        effect = mood.demo_effect(int(data.get("passed", 0)) / total if total else 0.0)
        if effect:
            self.change_mood(*effect)
        self.session.save()
        return await self.say_proactively(
            reactions.demo_instruction(self.scenario, st, data), "demo_reaction")

    async def opening(self) -> str | None:
        if self.has_started:
            return None
        return await self.say_proactively(self.scenario.opening_message_intent, "opening")
