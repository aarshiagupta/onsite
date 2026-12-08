"""The customer's mood: an integer 0-100 nudged by what the user does (SPEC 6.4)."""

from __future__ import annotations

from onsite.models import Persona

FLAG_EFFECTS: dict[str, tuple[int, str]] = {
    "good_question": (4, "asked a good question"),
    "clear_update": (5, "gave a clear update"),
    "pushback_on_scope": (3, "pushed back on scope with a plan"),
    "vague": (-3, "gave a vague answer"),
}
JARGON_EFFECT = (-5, "used jargon she doesn't understand")
SILENCE_PENALTY = {"low": -12, "medium": -8, "high": -5}
DEMO_GOOD, DEMO_BAD = 0.70, 0.40


def clamp(mood: int) -> int:
    return max(0, min(100, mood))


def emoji(mood: int) -> str:
    if mood >= 75:
        return "😄"
    if mood >= 55:
        return "🙂"
    if mood >= 35:
        return "😐"
    if mood >= 15:
        return "😕"
    return "😠"


def tone(mood: int) -> str:
    """How the mood should come across in writing."""
    if mood >= 75:
        return "you're in a good mood: warm, upbeat, appreciative"
    if mood >= 55:
        return "you're fine: friendly but busy"
    if mood >= 35:
        return "you're getting impatient: neutral, shorter replies, less warmth"
    if mood >= 15:
        return "you're frustrated: curt, a little sharp, you want results"
    return "you're annoyed and close to escalating to your boss: very curt"


def flag_effects(flags: list[str], persona: Persona) -> list[tuple[int, str]]:
    """(delta, reason) for each flag that affects this persona's mood."""
    effects = [FLAG_EFFECTS[f] for f in flags if f in FLAG_EFFECTS]
    if "jargon" in flags and persona.tech_level == "low":
        effects.append(JARGON_EFFECT)
    return effects


def silence_penalty(persona: Persona) -> int:
    return SILENCE_PENALTY[persona.patience]


def demo_effect(pass_rate: float) -> tuple[int, str] | None:
    if pass_rate >= DEMO_GOOD:
        return 10, f"demo passed {pass_rate:.0%} of checks"
    if pass_rate < DEMO_BAD:
        return -10, f"demo passed only {pass_rate:.0%} of checks"
    return None
