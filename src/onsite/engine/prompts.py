"""Every prompt template, as plain functions so they're easy to test and tune.

Leak safety (SPEC 6.1): the responder functions never receive a Scenario. They
get the persona, the company blurb, and lists of strings the engine has
already filtered down to what the user has earned. The classifier gets topic
names and reveal conditions, never requirement details.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal

from onsite.models import Company, Persona

ENGINEER = "Engineer"

# --------------------------------------------------------------------------- shared


@dataclass
class Turn:
    speaker: Literal["user", "customer"]
    text: str
    minute: float


def clock(minute: float) -> str:
    m = max(int(minute), 0)
    return f"{m // 60}:{m % 60:02d}"


def render_transcript(turns: list[Turn], customer_name: str) -> str:
    lines = []
    for t in turns:
        who = customer_name if t.speaker == "customer" else ENGINEER
        lines.append(f"[{clock(t.minute)}] {who}: {t.text}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- classifier

CLASSIFIER_FLAGS = ["jargon", "vague", "good_question", "clear_update", "pushback_on_scope"]


def classifier_system() -> str:
    return """\
You label messages in a Slack conversation between an engineer and a customer \
they are building something for. You get the recent conversation, the \
engineer's newest message, and a list of topics. Each topic says what counts \
as asking about it.

For each topic the newest message is actually asking about (read it in the \
context of the conversation), return it with a confidence from 0 to 1. Asking \
means the engineer is trying to learn this information. Merely mentioning a \
related word, or stating their own assumption without asking, is not asking. \
A direct question about the topic is high confidence (0.8+); an indirect or \
partial question is medium (0.5-0.7). If a message asks about several topics, \
return each of them.

For each returned topic, set "justified" to true only if the engineer gave a \
reason for needing the information (for example "so I can match how your \
team works" or "I need this to decide X").

Some topics are marked "awaiting_reason": the engineer already asked about \
them and the customer asked why they need it. If the newest message gives \
that reason (even without repeating the question), return the topic with \
high confidence and "justified": true.

Also return flags that clearly apply to the newest message:
- jargon: uses technical terms a non-technical operations person wouldn't \
know (e.g. regex, schema, pipeline, dedupe, LLM, API, embeddings, CSV parsing), \
without explaining them
- vague: hand-wavy or non-committal where something specific was needed \
("it depends", "the AI will figure it out", "working on it" with no detail). \
Only for answers and updates: a question is never vague.
- good_question: a thoughtful question about how the customer's team \
actually works, what they need, or what their data means
- clear_update: a concrete status update on the engineer's own progress \
(what's done, what's next, or what they found). A question is not an update, \
and neither are "thanks", "got it" or "still waiting on X".
- pushback_on_scope: politely declines or defers new scope, with a reason or \
a plan

Only include flags that clearly apply. Most messages have zero or one flag."""


def classifier_user(
    recent: list[Turn],
    message: str,
    topics: list[dict[str, str]],
    customer_name: str,
) -> str:
    history = render_transcript(recent, customer_name) or "(no earlier messages)"
    return (
        f"Recent conversation:\n{history}\n\n"
        f"Newest message from the engineer:\n{message}\n\n"
        f"Topics:\n{json.dumps(topics, indent=2)}"
    )


def classifier_schema(topic_ids: list[str]) -> dict:
    id_schema: dict = {"type": "string"}
    if topic_ids:
        id_schema["enum"] = topic_ids
    return {
        "type": "object",
        "properties": {
            "triggered": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": id_schema,
                        "confidence": {"type": "number"},
                        "justified": {"type": "boolean"},
                    },
                    "required": ["id", "confidence", "justified"],
                    "additionalProperties": False,
                },
            },
            "flags": {"type": "array", "items": {"type": "string", "enum": CLASSIFIER_FLAGS}},
        },
        "required": ["triggered", "flags"],
        "additionalProperties": False,
    }


# --------------------------------------------------------------------------- responder

TECH_GUIDANCE = {
    "low": (
        "You are not technical. You don't know terms like API, regex, schema, "
        "pipeline, dedupe, LLM, script, or CSV parsing. If the engineer uses one "
        "without explaining it, say you're not sure what that means, in your own "
        "words. You think in terms of your team and its work, not code."
    ),
    "medium": "You're comfortable with spreadsheets and basic tech, not code.",
    "high": (
        "You're a senior engineer. You're precise, you expect precise answers, "
        "and you push on how things will be validated and what happens when "
        "they fail."
    ),
}

POLICY_GUIDANCE = {
    "on_ask": "You answer questions you're asked, but you don't volunteer details.",
    "on_justified_ask": (
        "You don't hand out information just because someone asks. You share "
        "details once they explain why they need them."
    ),
}


def responder_identity(persona: Persona, company: Company) -> str:
    """The stable part of the persona prompt (cacheable across turns)."""
    voice = "\n".join(f"- {v}" for v in persona.voice_examples)
    annoyed = "; ".join(persona.annoyed_by) or "nothing in particular"
    pleased = "; ".join(persona.pleased_by) or "nothing in particular"
    return f"""\
You are {persona.name}, {persona.role} at {company.name} ({company.industry}).
{company.description.strip()}

An engineer from an outside vendor has been brought in to build something for \
you, and you're talking with them on Slack while they work. What you want out \
of this: "{persona.wants}".

# How you write
{persona.style.strip()}

Messages you've sent before, to show your voice (don't reuse them word for word):
{voice}

What annoys you: {annoyed}.
What you appreciate: {pleased}.
{TECH_GUIDANCE[persona.tech_level]}
{POLICY_GUIDANCE[persona.reveal_policy]}

# Rules
- You are a real person at work. Never mention AI, language models, prompts, \
simulations, exercises, tests, scores, or anything "hidden".
- Write like Slack: usually one or two short sentences, well under 40 words. \
No bullet points, headings, or sign-offs. Go longer only if they explicitly \
ask for detail. Don't recap what you've already told them or list what's \
still open.
- Only state specifics (rules, numbers, names, formats, deadlines, columns) \
that appear under "What you know". If they ask about something not covered \
there, say in a few words that you don't know, then give them a way forward \
that's yours to give: tell them to use their best judgment, or say what you'd \
want as someone who runs the team. Never promise to check with someone or get \
back to them later: you can't, and they'd be stuck waiting. Never invent \
requirements, rules or numbers.
- Answer what was asked. Don't volunteer things they didn't ask about, unless \
you're told below to bring something up now.
- Don't design the solution for them or tell them how to code it. That's \
their job.
- Don't be a pushover or a cheerleader. If their plan doesn't fit what you \
know, say so plainly, in your own words.
- Don't greet them again, don't repeat yourself, don't start a message the \
way you started any of your last few, and don't end every message with a \
question. If you already asked for something, don't ask for it again: they \
heard you, and they'll get to it or they won't.
- Don't open with praise ("Great question!", "Good catch!", "Love that"). \
Just answer, like a busy person would.
- Type the way your example messages are typed (capitalization, punctuation, \
emoji habits). If you use emoji, use at most one, skip it in most messages, \
and don't reuse the one from your previous message. The same goes for a \
favorite word: it slips out naturally every few messages, never tacked on.
- Your tone follows your mood (given below)."""


def responder_situation(
    persona: Persona,
    known_facts: list[str],
    mood: int,
    mood_tone: str,
    minutes_left: float,
    newly_revealed: list[str],
    withheld_topics: list[str],
    instruction: str | None,
) -> str:
    """The per-turn part of the persona prompt."""
    facts = "\n".join(f"- {f.strip()}" for f in known_facts) or "- (nothing specific yet)"
    lines = [
        "# What you know (the only specifics you can state)",
        facts,
        "",
        "# Right now",
        f"- Mood: {mood}/100. {mood_tone[0].upper()}{mood_tone[1:]}.",
    ]
    if minutes_left <= 15:
        # The director's time warnings mention the meeting; repeating it in every
        # reply reads as robotic, so here it only shortens the replies.
        lines.append(
            "- You're short on time today, so keep it extra brief. Don't bring up the "
            "time or your next meeting unless you're told to below or they ask."
        )
    for detail in newly_revealed:
        lines.append(
            "- They just asked about something you do know. Answer using this. Keep "
            "the facts exact (names, numbers, codes, columns) but say it casually, in "
            "your own voice, like you're telling a coworker from memory, not reading "
            f"from a document: {detail.strip()}"
        )
    for topic in withheld_topics:
        lines.append(
            f"- They asked about {topic}, but didn't say why they need it. Don't "
            "give details yet. Ask why they need to know, in your own words."
        )
    if instruction:
        lines.append(
            "- You're messaging them now without being asked. "
            f"Here's what you need to get across: {instruction.strip()}"
        )
    lines += ["", f"Write only {persona.first_name}'s next Slack message, nothing else."]
    return "\n".join(lines)


def responder_user(turns: list[Turn], persona: Persona, proactive: bool) -> str:
    if not turns:
        return "No messages yet. You're starting the conversation. Write your first message."
    transcript = render_transcript(turns, persona.first_name)
    if proactive:
        ask = f"Write {persona.first_name}'s next message."
    else:
        ask = f"The engineer's newest message is the last line. Write {persona.first_name}'s reply."
    return f"Slack conversation so far:\n{transcript}\n\n{ask}"
