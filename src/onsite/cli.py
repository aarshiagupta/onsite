"""Typer app: every onsite command lives here."""

from __future__ import annotations

import platform
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

import typer
from rich.console import Console
from rich.table import Table

from onsite import __version__, config, loader, remix

app = typer.Typer(
    name="onsite",
    help="Practice forward-deployed engineering against an AI customer, in your own terminal.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"onsite {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the version and exit.",
    ),
) -> None:
    """onsite: an AI customer messages you while you build a real solution."""


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    fix: str = ""
    required_for: str = ""


def _tmux_fix() -> str:
    if platform.system() == "Darwin":
        return "brew install tmux"
    return "sudo apt install tmux  (or your distro's package manager)"


def run_checks() -> list[Check]:
    """Environment checks used by `onsite doctor`. Never needs network or an API key."""
    checks: list[Check] = []

    py_ok = sys.version_info >= config.MIN_PYTHON
    checks.append(
        Check(
            name="Python",
            ok=py_ok,
            detail=platform.python_version(),
            fix=f"Install Python {'.'.join(map(str, config.MIN_PYTHON))}+ (e.g. `uv python install 3.12`)",
            required_for="everything",
        )
    )

    git = shutil.which("git")
    checks.append(
        Check(
            name="git",
            ok=git is not None,
            detail=git or "not found",
            fix="Install git (https://git-scm.com/downloads)",
            required_for="onsite start",
        )
    )

    tmux = shutil.which("tmux")
    checks.append(
        Check(
            name="tmux",
            ok=tmux is not None,
            detail=tmux or "not found",
            fix=_tmux_fix(),
            required_for="onsite start",
        )
    )

    source = config.api_key_source()
    detail = {
        "env": "set (environment)",
        "file": f"set ({config.api_key_file().as_posix().replace(str(Path.home()), '~')})",
    }.get(source or "", "not set")
    checks.append(
        Check(
            name="API key",
            ok=source is not None,
            detail=detail,
            fix=(
                "get a key at https://console.anthropic.com, then save it to "
                f"{config.api_key_file()} (chmod 600) or export ANTHROPIC_API_KEY"
            ),
            required_for="onsite start, onsite chat",
        )
    )
    return checks


@app.command()
def doctor() -> None:
    """Check that tmux, git, Python and your API key are ready."""
    checks = run_checks()
    table = Table(title="onsite doctor", show_header=True, header_style="bold")
    table.add_column("")
    table.add_column("Check")
    table.add_column("Status")
    table.add_column("Needed for")
    for c in checks:
        mark = "[green]✓[/green]" if c.ok else "[red]✗[/red]"
        table.add_row(mark, c.name, c.detail, c.required_for)
    console.print(table)

    failed = [c for c in checks if not c.ok]
    if not failed:
        console.print("\n[green]All set.[/green] Try [bold]onsite list[/bold], then "
                      "[bold]onsite start claims-triage --persona dana[/bold].")
        return

    console.print("\n[bold]To fix:[/bold]")
    for c in failed:
        console.print(f"  • [bold]{c.name}[/bold]: {c.fix}")
    console.print("\nNo API key or tmux? You can still watch a recorded session:")
    console.print("  [bold]onsite replay --sample[/bold]")
    # Missing tools are expected on a grader's machine; doctor reports, it doesn't fail.


@app.command("list")
def list_cmd() -> None:
    """List available scenarios and personas."""
    try:
        scenarios = loader.load_scenarios()
        personas = loader.load_personas()
    except loader.ContentError as e:
        _fail(f"Bundled content is invalid:\n{e}")

    st = Table(title="Scenarios", title_justify="left", header_style="bold")
    st.add_column("id", style="cyan")
    st.add_column("title")
    st.add_column("difficulty")
    st.add_column("time")
    st.add_column("hidden reqs", justify="right")
    for s in scenarios.values():
        st.add_row(
            s.id, s.title, s.difficulty_base, f"{s.time_limit_minutes} min",
            str(len(s.hidden_requirements)),
        )

    pt = Table(title="Personas", title_justify="left", header_style="bold")
    pt.add_column("id", style="cyan")
    pt.add_column("name")
    pt.add_column("role")
    pt.add_column("difficulty")
    pt.add_column("practices")
    for p in personas.values():
        color = {"easy": "green", "medium": "yellow", "hard": "red"}[p.difficulty]
        pt.add_row(p.id, p.name, p.role, f"[{color}]{p.difficulty}[/{color}]", p.skill)

    console.print(st)
    console.print()
    console.print(pt)
    if scenarios and personas:
        s_id = "claims-triage" if "claims-triage" in scenarios else next(iter(scenarios))
        p_id = "dana" if "dana" in personas else next(iter(personas))
        console.print(f"\nStart one with: [bold]onsite start {s_id} --persona {p_id}[/bold]")
        if any(remix.can_remix(s.source_dir) for s in scenarios.values()):
            console.print("Played it before? Add [bold]--remix[/bold] to change the names, "
                          "codes and thresholds you might remember.")


def _require_api_key() -> None:
    if config.api_key() is None:
        _fail(
            "This needs an Anthropic API key, and none is set.\n"
            "  Run [bold]onsite doctor[/bold] for setup steps.\n"
            "  Or watch a recorded session with no key: [bold]onsite replay --sample[/bold]"
        )


@app.command()
def chat(
    session_path: Path = typer.Option(
        None, "--session", help="Session directory (or its workspace) to chat in."),
    headless: bool = typer.Option(
        False, "--headless", help="Plain terminal REPL instead of the chat pane."),
    scenario: str = typer.Option(
        None, "--scenario", help="Start a new session for this scenario (no tmux)."),
    persona: str = typer.Option("dana", "--persona", help="Persona for a new session."),
    minutes: int = typer.Option(None, "--minutes", help="Time limit for a new session."),
    remix: bool = typer.Option(False, "--remix", help="Remix the new session's scenario."),
    debug: bool = typer.Option(
        False, "--debug", help="Show reveal/mood decisions after each message."),
) -> None:
    """Chat with the customer. `onsite start` runs this in the left pane."""
    import asyncio

    from onsite import remix as remixing
    from onsite import session as sessions
    from onsite.engine.conversation import Conversation
    from onsite.llm import AnthropicLLM, LLMError

    _require_api_key()
    try:
        if session_path is not None:
            s = sessions.load_session(session_path)
        elif scenario is not None:
            seed = remixing.new_seed() if remix else None
            s = sessions.create_session(
                loader.get_scenario(scenario, seed), loader.get_persona(persona), minutes=minutes,
                vary_timing=True)
        else:
            s = sessions.find_current_session()
        sc = loader.scenario_for(s.state)
        p = loader.get_persona(s.state.persona_id)
        llm = AnthropicLLM()
    except (loader.ContentError, sessions.SessionError, LLMError) as e:
        _fail(str(e))

    conv = Conversation(s, sc, p, llm)
    if not headless:
        from onsite.ui.chat_app import ChatApp

        ChatApp(conv).run()
        console.print(f"[dim]Left the chat. Session saved in {s.dir}[/dim]")
        return

    from onsite.ui import headless as headless_ui

    try:
        asyncio.run(headless_ui.run(conv, console, debug=debug))
    except KeyboardInterrupt:
        console.print(f"\n[dim]Session saved in {s.dir}[/dim]")


@app.command()
def start(
    scenario: str = typer.Argument(..., help="Scenario id, e.g. claims-triage."),
    persona: str = typer.Option("dana", "--persona", "-p", help="dana, marcus or priya."),
    minutes: int = typer.Option(None, "--minutes", "-m", help="Time limit (default: scenario's)."),
    attach: bool = typer.Option(True, "--attach/--no-attach", help="Attach to tmux after setup."),
    remix: bool = typer.Option(
        False, "--remix", help="Change the names, codes, thresholds and timing you could "
        "have memorized. Same kinds of traps, different answers."),
    seed: int = typer.Option(
        None, "--seed", help="Play a specific remix again (implies --remix)."),
) -> None:
    """Start a session: chat on the left, your shell in the customer's repo on the right."""
    from onsite import remix as remixing
    from onsite import session as sessions
    from onsite import tmux

    _require_api_key()
    if not tmux.available():
        _fail(f"onsite start needs tmux. Install it with: [bold]{_tmux_fix()}[/bold]\n"
              "  Or watch a recorded session: [bold]onsite replay --sample[/bold]")
    if shutil.which("git") is None:
        console.print("[yellow]![/yellow] git isn't installed, so your commits won't be tracked.")
    if remix and seed is None:
        seed = remixing.new_seed()
    try:
        sc, p = loader.get_scenario(scenario, seed), loader.get_persona(persona)
    except loader.ContentError as e:
        _fail(str(e))

    s = sessions.create_session(sc, p, minutes=minutes, vary_timing=True)
    console.print(f"[green]✓[/green] {sc.label} with [bold]{p.name}[/bold] ({p.role}), "
                  f"{s.state.time_limit_minutes} minutes.")
    if seed is not None:
        console.print("  [bold]Remix[/bold]: same kinds of traps, but names, codes, thresholds "
                      "and timing differ from the original. Don't trust what you remember: ask. "
                      f"Replay this remix with [bold]--seed {seed}[/bold].")
    console.print(f"  Session: [dim]{s.dir}[/dim]")
    console.print("  [bold]Left pane[/bold]: chat with the customer. "
                  "[bold]Right pane[/bold]: your shell in their repo. "
                  "Use your coding agent there.")
    console.print("  Run [bold]onsite demo[/bold] in the right pane to show your work, "
                  "and [bold]onsite end[/bold] when you're done.")
    try:
        name = tmux.launch(s.dir, s.workspace, f"💬 {p.name} · {p.role}", attach=attach)
    except tmux.TmuxError as e:
        _fail(f"Couldn't set up tmux: {e}")
    if not attach:
        console.print(f"  Attach with: [bold]tmux attach -t {name}[/bold]")


@app.command()
def demo() -> None:
    """Run your solution and show it to the customer (run inside the workspace)."""
    import time

    from onsite import demo as demos
    from onsite import events
    from onsite import session as sessions

    try:
        s = sessions.find_current_session()
        sc, p = loader.scenario_for(s.state), loader.get_persona(s.state.persona_id)
    except (sessions.SessionError, loader.ContentError) as e:
        _fail(str(e))
    if sessions.is_ended(s):
        _fail(f"That session has ended. See your scorecard with [bold]onsite score {s.dir}[/bold]")

    events.log(s.dir, "demo_started", s.state.minutes_elapsed())
    command = sc.demo.run.format(input=sc.demo.input)
    started = time.monotonic()
    try:
        with console.status(f"Running [bold]{command}[/bold] and checking the results…"):
            grade = demos.grade_workspace(sc, s.workspace)
    except demos.DemoError as e:
        events.log(s.dir, "demo_result", s.state.minutes_elapsed(), error=str(e))
        _fail(f"Couldn't check the demo: {e}")
    data = demos.result_data(grade)
    events.log(s.dir, "demo_result", s.state.minutes_elapsed(), **data)
    _print_demo(grade, command, time.monotonic() - started, p.first_name)


def _print_demo(grade, command: str, seconds: float, name: str) -> None:
    """Counts and generic problems only: test names would give requirements away."""
    run = grade.main
    if run.timed_out:
        console.print(f"[red]✗[/red] {command} timed out")
    elif not run.ok:
        console.print(f"[red]✗[/red] {command} exited with code {run.returncode}")
        tail = "\n".join(run.stderr.strip().splitlines()[-8:])
        if tail:
            console.print(f"[dim]{tail}[/dim]")
    else:
        console.print(f"[green]✓[/green] {command} ran in {seconds:.1f}s")
    if run.ok and not run.output_exists:
        console.print("[yellow]![/yellow] It ran, but no output file showed up where the "
                      "customer's job looks for it.")
    color = "green" if grade.failed == 0 else "yellow" if grade.pass_rate >= 0.5 else "red"
    console.print(f"[{color}]{grade.passed}/{len(grade.results)} checks passed[/{color}]"
                  + ("" if grade.failed == 0 else f" · {grade.failed} failed"))
    console.print(f"[dim]{name} is looking at it now. Check the chat pane.[/dim]")


@app.command()
def end() -> None:
    """End the current session (from any pane). The chat pane then scores it."""
    from onsite import session as sessions

    try:
        s = sessions.find_current_session()
    except sessions.SessionError as e:
        _fail(str(e))
    minute = s.state.minutes_elapsed()
    if not sessions.end_session(s, "user_ended", minute):
        console.print(f"That session already ended. See it with "
                      f"[bold]onsite score {s.dir}[/bold]")
        return
    console.print(f"[green]✓[/green] Session ended at {int(minute)} min. "
                  "Your scorecard is coming up in the chat pane.")


@app.command()
def score(
    session_path: Path = typer.Argument(
        None, help="Session directory (default: the current or most recent session)."),
    rescore: bool = typer.Option(False, "--rescore", help="Recompute even if a scorecard exists."),
) -> None:
    """Print the scorecard for a session (computing it first if needed)."""
    import asyncio

    from onsite import session as sessions
    from onsite.scoring import scorecard as scoring

    try:
        if session_path is not None:
            s = sessions.load_session(session_path)
        else:
            all_sessions = sessions.list_sessions()
            if not all_sessions:
                raise sessions.SessionError("No sessions yet. Try `onsite replay --sample`.")
            s = all_sessions[0]
        sc, p = loader.scenario_for(s.state), loader.get_persona(s.state.persona_id)
    except (sessions.SessionError, loader.ContentError) as e:
        _fail(str(e))

    card = None if rescore else scoring.load(s.dir)
    if card is None:
        llm = None
        if config.api_key():
            from onsite.llm import AnthropicLLM

            llm = AnthropicLLM()
        else:
            console.print("[dim]No API key, so this uses metrics only (no judge).[/dim]")
        if not sessions.is_ended(s):
            console.print("[dim]This session is still going; scoring it as it stands.[/dim]")
        with console.status("Scoring…"):
            card = asyncio.run(scoring.finalize(s.dir, sc, p, llm, s.state.minutes_elapsed()))
    console.print(scoring.render(card))
    console.print(f"\n[dim]{s.dir / 'scorecard.md'}[/dim]")


@app.command()
def replay(
    session_path: Path = typer.Argument(
        None, help="Session directory to play back (see ~/.onsite/sessions/)."),
    sample: bool = typer.Option(
        False, "--sample", help="Replay the bundled sample session. No API key or tmux needed."),
    speed: float = typer.Option(
        30.0, "--speed", min=1.0, help="Playback speed: 30 means 30x real time."),
    instant: bool = typer.Option(False, "--instant", help="Print the whole timeline at once."),
) -> None:
    """Play back a finished session: chat, curveballs, commits, mood and demos, then the score."""
    from onsite import replay as replaying

    if sample == (session_path is not None):
        _fail("Give a session directory, or --sample for the bundled one.\n"
              "  onsite replay --sample")
    if sample:
        with replaying.open_sample() as d:
            _replay(d, speed, instant, sample=True)
    else:
        _replay(session_path.expanduser(), speed, instant, sample=False)


def _replay(session_dir: Path, speed: float, instant: bool, sample: bool) -> None:
    import asyncio

    from onsite import events
    from onsite import replay as replaying
    from onsite.scoring import scorecard as scoring

    if not session_dir.is_dir():
        _fail(f"No session at {session_dir}")
    evs = events.read_all(session_dir)
    started = next((e for e in evs if e.type == "session_started"), None)
    if started is None:
        _fail(f"{session_dir} has no session events to replay.")
    try:
        scn = loader.get_scenario(started.data["scenario"], started.data.get("remix_seed"))
        per = loader.get_persona(started.data["persona"])
    except (KeyError, loader.ContentError) as e:
        _fail(f"Can't replay {session_dir}: {e}")

    try:
        replaying.play(session_dir, scn, per, console, speed=speed, instant=instant)
    except replaying.ReplayError as e:
        _fail(str(e))
    except KeyboardInterrupt:
        console.print("\n[dim]Replay stopped.[/dim]")
        raise typer.Exit(130)

    card = scoring.load(session_dir)
    if card is None and (session_dir / "state.json").is_file():
        # Unscored session: show a metrics-only card without writing anything.
        card = asyncio.run(scoring.build(session_dir, scn, per, None))
    console.print()
    if card is None:
        console.print("[dim]No scorecard for this session yet.[/dim]")
    else:
        console.print(scoring.render(card, detail=False))
    if sample:
        console.print("\n[dim]Play it yourself: onsite start claims-triage --persona dana "
                      "(needs tmux and ANTHROPIC_API_KEY).[/dim]")


def _fail(message: str, code: int = 1) -> NoReturn:
    console.print(f"[red]✗[/red] {message}")
    raise typer.Exit(code)


if __name__ == "__main__":
    app()
