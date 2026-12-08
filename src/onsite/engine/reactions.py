"""How the customer reacts to things that happen outside the chat (demos)."""

from __future__ import annotations

from typing import Any

from onsite.models import Scenario, SessionState

MAX_PROBLEMS = 3


def demo_instruction(scenario: Scenario, state: SessionState, data: dict[str, Any]) -> str:
    """What the customer needs to get across after a demo_result.

    Failures tied to something the user has already learned (a revealed
    requirement or a fired curveball) are described specifically. Anything
    else is only a vague unease about its topic, so a demo never leaks a
    requirement the user hasn't asked about.
    """
    passed, failed = int(data.get("passed", 0)), int(data.get("failed", 0))
    total = passed + failed
    known = set(state.revealed) | set(state.fired_curveballs)
    # A curveball that hasn't happened yet isn't on the customer's mind at all.
    unfired = {c.id for c in scenario.curveballs} - set(state.fired_curveballs)

    lines = ["They just showed you a demo of what they've built, and you tried it out."]
    if data.get("timed_out"):
        lines.append("It hung and never finished, so you couldn't see any results.")
    elif not data.get("run_ok", True):
        lines.append("It crashed with an error when they ran it.")
    elif not data.get("output_exists", True):
        lines.append("It ran, but you couldn't find the results file anywhere you'd expect.")

    problems: list[str] = []
    vague: list[str] = []
    for r in data.get("results", []):
        if r.get("passed"):
            continue
        rid = r.get("requirement_id")
        if rid in known and r.get("message"):
            problems.append(r["message"])
        elif rid and rid not in unfired:
            topic = scenario.topic_of(rid)
            if topic not in vague:
                vague.append(topic)

    broke = data.get("timed_out") or not data.get("run_ok", True) \
        or not data.get("output_exists", True)
    # Failures the customer can't know about yet (an unfired curveball) aren't
    # hers to notice, so with nothing else wrong she's simply happy with it.
    clean = bool(total) and not broke and not problems and not vague
    if clean:
        lines.append("Everything you checked looks right to you.")
    elif total:
        lines.append(f"Roughly {passed} of the {total} things you care about look right.")
    for p in problems[:MAX_PROBLEMS]:
        lines.append(f"You noticed: {p}.")
    for topic in vague[: max(0, MAX_PROBLEMS - len(problems))]:
        lines.append(f"Something about {topic} doesn't look right to you, but you can't "
                     "say exactly what.")
    if clean:
        lines.append(
            "React in character to the demo itself: tell them briefly, in plain words, that "
            "it looks right to you and you're happy with it. Don't bring up anything else, "
            "invent problems, or ask to see more of what already works."
        )
    else:
        lines.append(
            "React in character: say what you think in plain words (no numbers read out like "
            "a report), mention what bothers you most, and what you want to see next."
        )
    return " ".join(lines)
