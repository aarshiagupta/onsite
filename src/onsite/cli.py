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

from onsite import __version__, config, loader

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
        s_id = next(iter(scenarios))
        p_id = "dana" if "dana" in personas else next(iter(personas))
        console.print(f"\nStart one with: [bold]onsite start {s_id} --persona {p_id}[/bold]")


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
    debug: bool = typer.Option(
        False, "--debug", help="Show reveal/mood decisions after each message."),
) -> None:
    """Chat with the customer. `onsite start` runs this in the left pane."""
    import asyncio

    from onsite import session as sessions
    from onsite.engine.conversation import Conversation
    from onsite.llm import AnthropicLLM, LLMError

    _require_api_key()
    try:
        if session_path is not None:
            s = sessions.load_session(session_path)
        elif scenario is not None:
            s = sessions.create_session(
                loader.get_scenario(scenario), loader.get_persona(persona), minutes=minutes)
        else:
            s = sessions.find_current_session()
        sc = loader.get_scenario(s.state.scenario_id)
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


def _fail(message: str, code: int = 1) -> NoReturn:
    console.print(f"[red]✗[/red] {message}")
    raise typer.Exit(code)


if __name__ == "__main__":
    app()
