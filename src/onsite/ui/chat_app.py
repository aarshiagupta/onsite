"""The Slack-style chat pane (Textual). `onsite start` runs it in the left tmux pane."""

from __future__ import annotations

import asyncio

from rich.markup import escape
from textual.app import App, ComposeResult
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, Static

from onsite import events
from onsite import session as sessions
from onsite.engine import mood
from onsite.engine.conversation import Conversation
from onsite.engine.director import Director
from onsite.engine.prompts import clock
from onsite.llm import LLMError
from onsite.scoring import scorecard as scoring
from onsite.watch import FileWatcher, GitPoller

TICK_SECONDS = 5
GIT_POLL_SECONDS = 10
GRACE_MINUTES = 5  # after time's up, how long to wait for a last demo before ending


def countdown(minutes_left: float) -> str:
    secs = max(int(minutes_left * 60), 0)
    return f"{secs // 60}:{secs % 60:02d}"


class Message(Static):
    """One chat message: name and time on top, text below."""

    def __init__(self, who: str, text: str, minute: float, kind: str):
        color = {"customer": "magenta", "user": "cyan", "system": "yellow"}[kind]
        body = escape(text)
        super().__init__(
            f"[bold {color}]{escape(who)}[/] [dim]{clock(minute)}[/]\n{body}",
            classes=f"msg {kind}",
        )


class ScorecardScreen(ModalScreen):
    """The scorecard, shown over the chat when the session ends."""

    BINDINGS = [("escape", "dismiss", "Close"), ("q", "dismiss", "Close")]
    CSS = """
    ScorecardScreen { align: center middle; }
    #card { width: 96%; height: 92%; border: round $accent; padding: 1 2; background: $surface; }
    """

    def __init__(self, card: scoring.Scorecard, saved_to: str):
        super().__init__()
        self.card = card
        self.saved_to = saved_to

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="card"):
            yield Static(scoring.render(self.card))
            yield Static(f"\n[dim]Saved to {escape(self.saved_to)} · q or Esc to close[/dim]")


class ChatApp(App):
    CSS = """
    Screen { layout: vertical; }
    #header { height: 2; padding: 0 1; background: $boost; }
    #messages { height: 1fr; padding: 1 1 0 1; }
    .msg { margin: 0 0 1 0; }
    .system { color: $text-muted; }
    #typing { height: 1; padding: 0 1; color: $text-muted; }
    #input { margin: 0 0; }
    """
    TITLE = "onsite"
    BINDINGS = [("ctrl+q", "quit", "Leave chat (session keeps going)")]

    def __init__(self, conv: Conversation, director: Director | None = None,
                 tick_seconds: float = TICK_SECONDS, watch: bool = True):
        super().__init__()
        self.conv = conv
        self.director = director or Director(conv)
        self.tick_seconds = tick_seconds
        self._ticking = False
        self.ended = conv.state.status == "ended"
        self.scorecard: scoring.Scorecard | None = None
        conv.on_typing = self._set_typing
        self.tailer = events.Tailer(conv.session.dir)
        self._polling = False
        self.watch = watch and conv.session.workspace.is_dir()
        self.file_watcher = FileWatcher(conv.session.workspace) if self.watch else None
        self.git_poller: GitPoller | None = None

    # ------------------------------------------------------------------ layout

    def compose(self) -> ComposeResult:
        yield Static(id="header")
        yield VerticalScroll(id="messages")
        yield Static("", id="typing")
        yield Input(placeholder=f"Message {self.conv.persona.first_name}…", id="input")

    async def on_mount(self) -> None:
        self.refresh_header()
        self.set_interval(1, self.refresh_header)
        for t in self.conv.transcript:  # resuming
            await self._add(t.speaker, t.text, t.minute)
        self.query_one("#input", Input).focus()
        self.set_interval(1, self._poll_events)
        if self.watch:
            self.file_watcher.start()
            self.git_poller = GitPoller(self.conv.session.workspace)
            self.set_interval(GIT_POLL_SECONDS, self._poll_git)
        self.run_worker(self._start(), exclusive=False)

    def on_unmount(self) -> None:
        if self.file_watcher is not None:
            self.file_watcher.stop()

    async def _start(self) -> None:
        try:
            text = await self.conv.opening()
        except LLMError as e:
            await self._add("system", f"✗ {e}", self.conv.minute())
            return
        if text:
            await self._add("customer", text, self.conv.minute())
        self.set_interval(self.tick_seconds, self._tick)

    # ------------------------------------------------------------------ rendering

    def refresh_header(self) -> None:
        conv, p = self.conv, self.conv.persona
        total = len(conv.scenario.hidden_requirements)
        left = conv.minutes_left()
        timer = f"⏱ {countdown(left)}" if left > 0 else "⏱ time's up"
        self.query_one("#header", Static).update(
            f"[b]💬 {escape(p.name)}[/b] · {escape(p.role)}\n"
            f"{timer} · found {conv.found}/{total} · {mood.emoji(conv.state.mood)}"
        )

    def _set_typing(self, typing: bool) -> None:
        if not self.is_running:
            return
        text = f"{self.conv.persona.first_name} is typing…" if typing else ""
        self.query_one("#typing", Static).update(text)

    async def _add(self, kind: str, text: str, minute: float) -> None:
        who = {"customer": self.conv.persona.first_name, "user": "you", "system": "onsite"}[kind]
        box = self.query_one("#messages", VerticalScroll)
        await box.mount(Message(who, text, minute, kind))
        box.scroll_end(animate=False)
        self.refresh_header()

    async def system(self, text: str) -> None:
        await self._add("system", text, self.conv.minute())

    # ------------------------------------------------------------------ input

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        event.input.clear()
        if not text:
            return
        if text in ("/quit", "/exit"):
            self.exit()
            return
        if text == "/end":
            sessions.end_session(self.conv.session, "user_ended", self.conv.minute())
            await self.finish("user_ended")
            return
        if self.ended:
            await self.system("This session is over. /quit to leave.")
            return
        await self._add("user", text, self.conv.minute())
        self.run_worker(self._reply(text), exclusive=False)

    async def _reply(self, text: str) -> None:
        try:
            result = await self.conv.handle_user_message(text)
        except LLMError as e:
            await self.system(f"✗ {e}")
            return
        await self._add("customer", result.reply, self.conv.minute())

    # ------------------------------------------------------------------ director

    async def finish(self, reason: str) -> None:
        """The session ended (here, via `onsite end`, or time ran out)."""
        if self.ended:
            return
        self.ended = True
        st = self.conv.state
        st.status, st.ended_reason = "ended", reason
        self.conv.session.save()
        await self.system("Session over. Scoring it now…")
        self.run_worker(self._score(), exclusive=False)

    async def _score(self) -> None:
        conv = self.conv
        self.query_one("#typing", Static).update("Scoring your session…")
        try:
            card = await scoring.finalize(conv.session.dir, conv.scenario, conv.persona,
                                          conv.llm, conv.minute())
        finally:
            self.query_one("#typing", Static).update("")
        self.scorecard = card
        await self.system(f"Scorecard: {card.overall}/100. Saved to {conv.session.dir}. "
                          "/quit to leave.")
        self.push_screen(ScorecardScreen(card, str(conv.session.dir / "scorecard.md")))

    # ------------------------------------------------------------------ outside world

    async def _poll_events(self) -> None:
        """React to events other processes appended (onsite demo / onsite end)."""
        if self._polling:
            return
        self._polling = True
        try:
            if self.file_watcher is not None:
                for path in self.file_watcher.flush():
                    self.conv.log("file_changed", path=path)
            for e in self.tailer.poll():
                await self._on_event(e)
        finally:
            self._polling = False

    async def _on_event(self, e: events.Event) -> None:
        if e.type == "session_ended":
            await self.finish(e.data.get("reason", "user_ended"))
        elif self.ended:
            return
        elif e.type == "demo_started":
            await self.system(f"{self.conv.persona.first_name} is trying out your demo…")
        elif e.type == "demo_result" and e.data.get("error"):
            await self.system(f"The demo couldn't be checked: {e.data['error']}")
        elif e.type == "demo_result":
            try:
                reply = await self.conv.react_to_demo(e.data)
            except LLMError as err:
                await self.system(f"✗ {err}")
                return
            await self._add("customer", reply, self.conv.minute())

    async def _poll_git(self) -> None:
        if self.git_poller is None:
            return
        for sha, message in await asyncio.to_thread(self.git_poller.poll):
            self.conv.log("git_commit", sha=sha, message=message)

    async def _tick(self) -> None:
        if self._ticking or self.ended:  # skip while a slow tick is still generating
            return
        overtime = self.conv.minute() - self.conv.state.time_limit_minutes
        if overtime >= GRACE_MINUTES:
            sessions.end_session(self.conv.session, "time_up", self.conv.minute())
            await self.finish("time_up")
            return
        self._ticking = True
        try:
            fired = await self.director.tick()
            if fired is not None:
                await self._add("customer", fired.reply, self.conv.minute())
            hint = self.director.hint()
            if hint:
                await self.system(hint)
        except LLMError as e:
            await self.system(f"✗ {e}")
        finally:
            self._ticking = False
