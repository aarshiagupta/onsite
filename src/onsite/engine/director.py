"""The director: the customer's proactive behavior (SPEC 6.5).

Ticked every few seconds by the chat UI. Each tick it checks, in order:
time curveballs, event curveballs, scope creep, design challenges, an early
demo request, a silence ping, and time warnings. Anything due is queued, and
at most one proactive message goes out per 60 seconds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from onsite import events
from onsite.engine import mood
from onsite.engine.conversation import Conversation

SPACING_SECONDS = 60
DEMO_HINT = ("Tip: run `onsite demo` in your shell pane to show {name} what "
             "you've built. Your solution is scored on your last demo, and you haven't run one yet.")


@dataclass
class Action:
    key: str            # unique, e.g. "curveball:no_auto_reject"
    reason: str         # customer_message.reason
    instruction: str    # what the customer needs to get across
    before: Callable[[], None] = lambda: None   # state/events to apply as it fires
    valid: Callable[[], bool] = lambda: True    # re-checked right before firing


@dataclass
class Fired:
    action: Action
    reply: str


@dataclass
class Director:
    conv: Conversation
    spacing_seconds: float = SPACING_SECONDS
    queue: list[Action] = field(default_factory=list)

    # ------------------------------------------------------------------ helpers

    @property
    def state(self):
        return self.conv.state

    def _queued(self, key: str) -> bool:
        return any(a.key == key for a in self.queue)

    def _event_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for e in events.read_all(self.conv.session.dir):
            counts[e.type] = counts.get(e.type, 0) + 1
        return counts

    def minutes_quiet(self) -> float:
        last = self.state.last_user_message_minute or 0.0
        return self.conv.minute() - last

    def hint(self) -> str | None:
        """An onsite tip (not a customer message) if the user hasn't demoed yet.

        Shown at most twice: halfway through, and when 10 minutes are left.
        """
        st = self.state
        if st.demos_run or st.status == "ended":
            return None
        half = self.conv.minute() >= st.time_limit_minutes / 2
        late = self.conv.minutes_left() <= 10
        for key, due in (("hint:demo_late", late), ("hint:demo_half", half)):
            if due and key not in st.director_fired:
                # Reaching "late" first (short sessions) also covers "half".
                st.director_fired += [k for k in ("hint:demo_half", key)
                                      if k not in st.director_fired]
                self.conv.session.save()
                return DEMO_HINT.format(name=self.conv.persona.first_name)
        return None

    # ------------------------------------------------------------------ checks

    def due(self) -> list[Action]:
        """Actions that became due since the last call (also appended to the queue)."""
        conv, st, sc, p = self.conv, self.state, self.conv.scenario, self.conv.persona
        minute, found = conv.minute(), []

        def add(action: Action) -> None:
            if not self._queued(action.key):
                found.append(action)

        counts = None
        for cb in sc.curveballs:
            if cb.id in st.fired_curveballs:
                continue
            t = cb.trigger
            if t.type == "time":
                ready = minute >= st.schedule.get(f"curveball:{cb.id}", t.at_minute)
            else:
                counts = counts if counts is not None else self._event_counts()
                ready = counts.get(t.event, 0) >= t.nth
            if ready:
                add(self._curveball(cb))

        if p.behaviors.scope_creep:
            for item in sc.scope_creep:
                at = st.schedule.get(f"scope:{item.id}", item.at_minute)
                if item.id not in st.fired_scope_creep and minute >= at:
                    add(self._scope_creep(item))

        if p.behaviors.challenges_design:
            for i, ch in enumerate(sc.design_challenges):
                at = st.schedule.get(f"challenge:{i}", ch.at_minute)
                if i not in st.fired_design_challenges and minute >= at:
                    add(self._design_challenge(i, ch))

        early = p.behaviors.early_demo_request_min
        if early is not None and minute >= early and "early_demo" not in st.director_fired:
            add(self._one_off(
                "early_demo", "early_demo_request",
                "Ask to see whatever they have so far. You want something you can look at, "
                "even if it's rough.",
            ))

        if self._silence_due():
            add(self._silence_ping())

        left = conv.minutes_left()
        if left <= 10 and "warn_10" not in st.director_fired:
            add(self._one_off(
                "warn_10", "time_warning",
                "You have about 10 minutes before your next meeting. Ask where things stand "
                "and tell them to get ready to show you something.",
            ))
        if left <= 0 and "warn_0" not in st.director_fired:
            add(self._one_off(
                "warn_0", "time_up",
                "You have to jump into a meeting right now. Ask them to show you what they "
                "have.",
            ))

        self.queue.extend(found)
        return found

    def _silence_due(self) -> bool:
        if self.conv.minutes_left() <= 0:
            return False  # time's up; the time_up nudge covers it
        threshold = self.conv.persona.silence_threshold_min
        st = self.state
        last_activity = max(st.last_user_message_minute or 0.0, st.last_silence_ping_minute or 0.0)
        return self.conv.minute() - last_activity >= threshold

    # ------------------------------------------------------------------ actions

    def _curveball(self, cb) -> Action:
        def before():
            self.state.fired_curveballs.append(cb.id)
            self.conv.log("curveball_fired", id=cb.id)
        return Action(f"curveball:{cb.id}", f"curveball:{cb.id}",
                      f"This is new and important. {cb.message_intent.strip()}", before)

    def _scope_creep(self, item) -> Action:
        def before():
            self.state.fired_scope_creep.append(item.id)
            self.conv.log("scope_creep_fired", id=item.id)
        return Action(f"scope:{item.id}", f"scope_creep:{item.id}",
                      f"Ask them to add this, in your own words: {item.request}", before)

    def _design_challenge(self, i: int, ch) -> Action:
        def before():
            self.state.fired_design_challenges.append(i)
            self.conv.log("design_challenge_fired", index=i, challenge=ch.challenge)
        return Action(f"design:{i}", "design_challenge",
                      f"Challenge their approach with this, in your own words: {ch.challenge}",
                      before)

    def _one_off(self, key: str, reason: str, instruction: str) -> Action:
        def before():
            self.state.director_fired.append(key)
        return Action(key, reason, instruction, before)

    def _silence_ping(self) -> Action:
        def before():
            quiet = round(self.minutes_quiet())
            self.state.last_silence_ping_minute = round(self.conv.minute(), 2)
            self.conv.log("silence_ping", minutes_quiet=quiet)
            self.conv.change_mood(mood.silence_penalty(self.conv.persona),
                                  f"no update for {quiet} min")

        quiet = round(self.minutes_quiet())
        return Action(
            "silence", "silence_ping",
            f"You haven't heard from them in about {quiet} minutes. Check in and ask how "
            "it's going. Let your mood show.",
            before, valid=self._silence_due,
        )

    # ------------------------------------------------------------------ tick

    def _spaced_out(self) -> bool:
        last = self.state.last_proactive_at
        if last is None:
            return True
        return (self.conv.clock.now() - last).total_seconds() >= self.spacing_seconds

    async def tick(self) -> Fired | None:
        """Queue anything newly due; send at most one message if spacing allows."""
        self.due()
        self.queue = [a for a in self.queue if a.valid()]
        if not self.queue or not self._spaced_out() or self.conv.lock.locked():
            return None
        action = self.queue.pop(0)
        action.before()
        self.conv.session.save()
        reply = await self.conv.say_proactively(action.instruction, action.reason)
        return Fired(action, reply)
