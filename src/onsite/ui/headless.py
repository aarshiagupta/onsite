"""Plain-terminal chat (`onsite chat --headless`): no Textual, no tmux.

For developing and tuning the engine. --debug shows what the classifier saw,
which requirements were revealed, and every mood change.
"""

from __future__ import annotations

import asyncio
import threading

from rich.console import Console
from rich.markup import escape

from onsite.engine import mood
from onsite.engine.conversation import Conversation, TurnResult
from onsite.engine.director import Director
from onsite.engine.prompts import clock
from onsite.llm import LLMError

HELP = "[dim]Type a message and press Enter. /status shows progress, /quit leaves.[/dim]"
TICK_SECONDS = 5


async def _ainput(console: Console, prompt: str) -> str:
    """console.input on a daemon thread, so Ctrl-C never waits on a blocked read."""
    loop = asyncio.get_running_loop()
    fut: asyncio.Future[str] = loop.create_future()

    def settle(setter, value):
        if not fut.done():
            setter(value)

    def worker():
        try:
            value = console.input(prompt)
        except BaseException as e:  # EOFError, KeyboardInterrupt
            loop.call_soon_threadsafe(settle, fut.set_exception, e)
        else:
            loop.call_soon_threadsafe(settle, fut.set_result, value)

    threading.Thread(target=worker, daemon=True).start()
    return await fut


async def _direct(director: Director, console: Console, debug: bool) -> None:
    """Background task: let the customer message first when something is due."""
    conv = director.conv
    while True:
        await asyncio.sleep(TICK_SECONDS)
        try:
            fired = await director.tick()
        except LLMError as e:
            console.print(f"\n[red]✗ {e}[/red]")
            continue
        if fired is None:
            continue
        console.print()
        if debug:
            console.print(f"[dim]  ↳ director: {fired.action.reason}[/dim]")
        _customer_line(console, conv, fired.reply)
        console.print(_prompt(conv), end="")  # the input line is still waiting


def _customer_line(console: Console, conv: Conversation, text: str) -> None:
    name = conv.persona.first_name
    console.print(f"[dim]{clock(conv.minute())}[/dim] [bold magenta]{name}:[/bold magenta] "
                  f"{escape(text)}")


def _prompt(conv: Conversation) -> str:
    total = len(conv.scenario.hidden_requirements)
    left = conv.minutes_left()
    return (f"[dim]{mood.emoji(conv.state.mood)} {conv.found}/{total} found · "
            f"{int(left)}m left[/dim] [bold cyan]you ›[/bold cyan] ")


def _debug(console: Console, r: TurnResult) -> None:
    c = r.classification
    parts = []
    if c is not None:
        if c.error:
            parts.append(f"[red]classifier error: {escape(c.error)}[/red]")
        trig = ", ".join(f"{t.id} {t.confidence:.2f}{' (why)' if t.justified else ''}"
                         for t in c.triggered) or "none"
        parts.append(f"asked about: {trig}")
        if c.flags:
            parts.append(f"flags: {', '.join(c.flags)}")
    if r.revealed:
        parts.append(f"[green]revealed: {', '.join(r.revealed)}[/green]")
    if r.withheld:
        parts.append(f"[yellow]withheld: {', '.join(r.withheld)}[/yellow]")
    for ch in r.mood_changes:
        parts.append(f"mood {ch.old}→{ch.new} ({ch.reason})")
    console.print(f"[dim]  ↳ {' · '.join(parts)}[/dim]")


def _status(console: Console, conv: Conversation) -> None:
    st, total = conv.state, len(conv.scenario.hidden_requirements)
    u = conv.llm.usage
    console.print(
        f"[dim]mood {st.mood} {mood.emoji(st.mood)} · found {conv.found}/{total} · "
        f"{clock(conv.minute())} elapsed, {int(conv.minutes_left())}m left · "
        f"{u.calls} API calls, ${u.cost_usd:.3f} so far[/dim]"
    )


async def run(conv: Conversation, console: Console, debug: bool = False) -> None:
    p = conv.persona
    console.rule(f"💬 {p.name} · {p.role} · {conv.scenario.company.name}")
    console.print(HELP)
    console.print(f"[dim]workspace: {conv.session.workspace}[/dim]\n")

    for t in conv.transcript:  # resuming: show what was said before
        who = f"[bold magenta]{p.first_name}:[/bold magenta]" if t.speaker == "customer" \
            else "[bold cyan]you:[/bold cyan]"
        console.print(f"[dim]{clock(t.minute)}[/dim] {who} {escape(t.text)}")

    if not conv.has_started:
        try:
            with console.status(f"{p.first_name} is typing…"):
                text = await conv.opening()
            _customer_line(console, conv, text)
        except LLMError as e:
            console.print(f"[red]✗ {e}[/red]")
            return

    ticker = asyncio.create_task(_direct(Director(conv), console, debug))
    try:
        await _loop(conv, console, debug)
    finally:
        ticker.cancel()
    _status(console, conv)
    console.print(f"[dim]Session saved in {conv.session.dir}[/dim]")
    console.print(f"[dim]Resume with: onsite chat --headless --session {conv.session.dir}[/dim]")


async def _loop(conv: Conversation, console: Console, debug: bool) -> None:
    p = conv.persona
    while True:
        try:
            line = await _ainput(console, _prompt(conv))
        except (EOFError, KeyboardInterrupt):
            console.print()
            break
        line = line.strip()
        if not line:
            continue
        if line in ("/quit", "/exit", "/q"):
            break
        if line in ("/status", "/s"):
            _status(console, conv)
            continue
        if line in ("/help", "/?"):
            console.print(HELP)
            continue
        try:
            with console.status(f"{p.first_name} is typing…"):
                result = await conv.handle_user_message(line)
        except LLMError as e:
            console.print(f"[red]✗ {e}[/red]")
            continue
        if debug:
            _debug(console, result)
        _customer_line(console, conv, result.reply)
