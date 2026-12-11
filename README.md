# onsite

**onsite is a terminal practice environment for forward-deployed engineering.**
An AI customer messages you with vague requirements, hidden constraints and
mid-session curveballs while you build a real solution in your own shell, with
your own coding agent. It then tests your work against checks you never see and
gives you a scorecard that quotes what you said.

## Usage

### Install

Install it into a uv project (then run commands with `uv run onsite ...`):

```
uv add "git+https://github.com/aarshiagupta/onsite"
```

Or install it as a standalone tool (then run `onsite ...` directly):

```
uv tool install "git+https://github.com/aarshiagupta/onsite"
```

### Try it in 30 seconds (no API key, no tmux)

```
onsite replay --sample           # play back a full recorded session, ending with its scorecard
onsite replay --sample --instant # print the whole timeline at once
```

The sample is a full claims-triage session, so it gives that scenario's answers
away. Use `--remix` (below) when you play it yourself.

### Check your setup

```
onsite doctor   # check Python, git, tmux and your API key, with a fix for anything missing
onsite list     # list the scenarios and the customer personas you can practice with
```

### Play a session

`start` needs **tmux** and an **Anthropic API key**, either
`export ANTHROPIC_API_KEY=...` or saved to `~/.onsite/api_key`.
`replay --sample` needs neither.

```
onsite start claims-triage --persona dana         # open tmux: customer chat on the left, your shell on the right
onsite start claims-triage --persona marcus -m 45 # a harder customer, with a 45-minute clock
onsite start medical-bills --persona priya        # another scenario, with the hardest customer
onsite start claims-triage --remix                # same kinds of traps, different details
onsite start claims-triage --seed 4242            # play a specific remix again
```

### During the session

In the right pane, build the solution however you like (by hand or with your own
coding agent), commit as you go, and use:

```
onsite demo   # run your solution and the hidden acceptance checks; the customer reacts in chat
onsite end    # end the session early; the scorecard appears in the chat pane
```

### Afterwards

```
onsite score                                      # print the scorecard for your latest session
onsite replay ~/.onsite/sessions/<session-id>     # play back one of your own sessions (30x by default)
onsite replay ~/.onsite/sessions/<session-id> --speed 60
```

---

![onsite in tmux: the customer's chat on the left, your shell in their repo on the right](docs/img/two-pane.svg)

**[Project page](https://aarshiagupta.github.io/onsite/)** · **[Design (SPEC.md)](SPEC.md)**

## Why

| The problem | What onsite does |
| --- | --- |
| Coding practice hands you a clear spec. Real customers don't: the rules that matter live in their heads. | The customer only reveals a requirement when you ask a question that earns it. |
| Requirements change in the middle of the work. | Curveballs arrive mid-session, at a different minute each time. |
| "It works on my data" isn't done. | `onsite demo` runs hidden acceptance tests on your output and a held-out file you never saw. |
| Nobody tells you how the conversation went. | The scorecard grades discovery, the solution, curveball handling and communication, and quotes your own messages. |

## Features

- **Hidden requirements, gated in code.** The customer can't leak what you haven't
  earned: the model only ever sees the facts you've uncovered so far.
- **Three customers, three skills.** The same job feels different depending on who's asking.
- **Curveballs at varying times.** A mid-session change of plan, never at the same minute twice.
- **Demos graded by hidden tests.** Your code runs on the customer's file and on a held-out one you never saw.
- **A scorecard that quotes you.** Specific feedback tied to what you actually said and shipped.
- **Remix mode.** `--remix` regenerates a scenario's data and details from a seed, so you can replay it fresh.
- **Sealed answer key.** The acceptance tests ship sealed in the package, so they aren't sitting in plain sight.
- **Replay.** Every session is an append-only event log you can play back, chat and commits included.

## Customers

| Persona | Role | Difficulty | What you practice |
| --- | --- | --- | --- |
| Dana Reyes | Claims Operations Lead | easy | discovery |
| Marcus Chen | Senior Engineer, Internal Tools | medium | technical credibility |
| Priya Natarajan | VP of Claims | hard | scope management |

## Scenarios

Four jobs at the fictional Lumen Ridge Insurance, each with its own data, hidden
rules and curveballs. All of them can be remixed.

| Scenario | Difficulty | The job |
| --- | --- | --- |
| `claims-triage` | medium | Turn a messy claims export into a work queue |
| `medical-bills` | medium | Decide which medical bills to pay and which need a person |
| `claim-assignment` | medium | Route new claims to the right adjusters |
| `storm-fast-track` | hard | Pick which storm claims can skip the line |

## Scoring

| Dimension | Weight | What it measures |
| --- | --- | --- |
| Discovery | 30% | How many hidden requirements you uncovered (weighted by importance) |
| Solution | 30% | How many hidden acceptance checks your last demo passed |
| Curveball | 20% | Whether you acknowledged each change and shipped it |
| Communication | 20% | How you came across, graded for what this customer cares about |

## Requirements

- macOS or Linux
- Python 3.10+ and [uv](https://docs.astral.sh/uv/)
- git
- tmux and an Anthropic API key, for `onsite start` only

## Project layout

```
src/onsite/
  cli.py            the commands (Typer)
  session.py        creates a session: workspace, git repo, curveball schedule
  tmux.py           opens the two panes
  engine/           the customer: conversation, requirement gating, curveballs, mood
  scoring/          metrics, the LLM judge and the scorecard
  demo.py           runs your solution and the hidden acceptance tests
  remix.py          seeded variants of a scenario
  replay.py         plays back a session's event log
  content/
    personas/       Dana, Marcus and Priya
    scenarios/      the four scenarios, with sealed acceptance tests
tests/              pytest suite (no API key needed)
docs/               the project page
```

## Development

```
uv sync
uv run pytest -q              # the full suite; never calls the API
bash scripts/check_install.sh # install from GitHub into a fresh project and smoke-test it
```

## License

[MIT](LICENSE)
