---
title: onsite
---

# onsite

**onsite** is a Python command-line app for practicing forward-deployed engineering
interviews. Those interviews test discovery (asking the right questions), building
under ambiguity, handling scope changes mid-project, and keeping a non-technical
customer in the loop. Chat-only mock interviews can't test the building part, so
onsite puts an AI customer in a terminal pane next to your real shell. You build
a real solution there with your own tools and your own coding agent, while the
customer withholds requirements until you ask, changes the rules partway through,
reacts to your demos, and scores the whole session at the end.

**Code:** [github.com/aarshiagupta/onsite](https://github.com/aarshiagupta/onsite)

## Try it in 30 seconds

You don't need an API key or tmux to watch a recorded session:

```
uv init try-onsite && cd try-onsite
uv add "git+https://github.com/aarshiagupta/onsite.git"
uv run onsite replay --sample
```

The replay shows the chat, hidden requirements being found, mood changes,
curveballs, commits and demos in order, sped up 30×, and ends with the scorecard.
It's a full claims-triage session, so it gives that scenario's answers away;
play `medical-bills` if you want to go in fresh.

![onsite replay --sample: the second half of a session, ending with its scorecard](img/replay.svg)

## A real session, start to finish

`onsite start claims-triage --persona dana` opens tmux with two panes. On the left
is the customer, Dana, who runs claims operations at a fictional insurer and wants
her adjusters' queue sorted. On the right is your shell, inside a git repo holding
her nightly export (`data/claims.csv`) and an empty `triage.py`.

![The two-pane layout: Dana's chat on the left, your shell on the right after a commit and onsite demo](img/two-pane.svg)

**Discovery.** Dana's opening message is vague on purpose. The scenario has six
hidden requirements, such as leaving out closed claims, a priority rule, an exact
output format, a cryptic `adj_cd` column, Spanish-language notes and duplicate
rows. She shares each one only when you ask a question that earns it. The header
shows how many you've found (`found 6/6`) and her mood.

**Curveballs.** Partway through, the customer changes the rules. Here, at 0:25,
legal has just told her that nothing may be auto-rejected and that any claim
mentioning a lawyer must go to a person:

![A curveball arriving in the chat pane at 0:25](img/curveball.svg)

**Demos.** Running `onsite demo` in your shell runs your solution and checks the
output against hidden acceptance tests, including a held-out export your code has
never seen. The customer then reacts in the chat pane (the screenshot above shows
a 10/10 demo and her reply). She describes failures in her own words and never
reads out the test names, and she only mentions specific problems with things
you've already discussed. Your solution is scored on your last demo, so if you
haven't run one by halfway, onsite reminds you in the chat pane.

**The scorecard.** When time runs out or you run `onsite end`, an LLM judge reads
the whole session, combines its view with hard metrics (requirements found, checks
passed, how fast you adapted to each curveball, longest silence), and quotes real
moments back to you:

![The scorecard shown in the chat pane when the session ends](img/scorecard.svg)

Each session also saves `scorecard.md` and `transcript.md`, and
`onsite replay <session>` plays it back later.

## Two scenarios

Both are set at Lumen Ridge Insurance, a fictional regional insurer, so any of
the three customers below can run either one.

| Scenario | The job | What's hidden |
|---|---|---|
| `claims-triage` | Sort the adjusters' claims queue so urgent claims come first, with a priority, reason and needs-a-human flag for each. | Which claims count, the priority rules, a cryptic severity code, Spanish-language notes, resubmitted duplicates, and the exact output format. Curveballs: legal bans auto-rejects and sends lawyer claims to a person; it must work on tomorrow's export. |
| `medical-bills` | Decide which medical bills from clinics can be paid, which need a reviewer, and which are duplicates. | Resent bills typed differently, paying only on open claims, a $5,000 sign-off limit, a units column that turns per-unit prices into totals, treatment dated before the accident, and the exact output format. Curveballs: patient details must stay private and out of the results; it must work on tomorrow's intake. |

## Three customers, three skills

| Persona | Role | Difficulty | What it practices |
|---|---|---|---|
| **Dana Reyes** | Claims Operations Lead | easy | **Discovery.** Friendly and non-technical. She answers what you ask and never volunteers anything, so the score depends on the questions you think to ask. Jargon costs you. |
| **Marcus Chen** | Senior Engineer, Internal Tools | medium | **Technical credibility.** Blunt and protective of his pipeline. He only shares details once you explain why you need them, and he asks how you'll validate things. |
| **Priya Natarajan** | VP of Claims | hard | **Scope management.** Busy and impatient. She adds scope mid-session ("can it also flag fraud?"), wants a demo early, and hates "it depends". |

## How it works

- **The customer engine.** Each of your messages goes through two model calls. A
  small, fast **reveal classifier** decides which hidden requirements your
  question has earned, plus flags like "good question", "jargon" or "clear
  update" that move the customer's mood. The **persona** then writes the reply
  in character. A **director** runs on a timer to fire time- and event-based
  curveballs, scope creep and design challenges, ping you if you go quiet, and
  warn you as time runs out.
- **Hidden acceptance tests.** Each scenario ships a pytest suite and a held-out
  input file. `onsite demo` runs your code (`make triage INPUT=...`) on both and
  grades the output, so "it works" means it works on data you haven't seen.
- **The judge.** At the end, a judge model scores discovery, solution,
  adaptability and communication against the persona's rubric. Any quote it
  gives must appear word for word in your messages, or it's dropped. Its scores
  are blended with deterministic metrics so one model's opinion can't swing the
  result.
- **The tools it brings together.** It uses tmux for the two-pane layout,
  [Textual](https://textual.textualize.io/) for the chat pane,
  [Rich](https://rich.readthedocs.io/) for the scorecard and replay, and git for
  your commits, which the customer notices. pytest grades the demos, and the
  [Anthropic API](https://docs.anthropic.com/) powers the customer and the
  judge. Your own editor and coding agent run in the right-hand pane. Every
  process writes to one append-only `events.jsonl`, so the chat pane, `onsite
  demo` and `onsite end` stay in sync, and replay is just reading that file
  back.

## Design decision: requirements are gated in code, not in the prompt

The easy way to build an AI customer is to put every hidden requirement in its
system prompt and say "don't reveal these until asked". Models leak under
pressure, so a user who types "list all your requirements" would get them.

onsite never gives the persona anything it isn't allowed to say. The persona's
prompt is built only from public facts, requirements the classifier has already
marked as revealed, and curveballs that have already fired. The classifier sees
only each requirement's id, topic and reveal condition, never its details.
Demo reactions follow the same rule: if your code fails a check tied to a
requirement you haven't discovered, the customer can only say something feels
off about that topic. There's nothing in context to leak, and tests check this for both the
replies and the demo reactions.

The same idea extends to your coding agent, which runs on the same machine.
Each workspace has an `AGENTS.md` and a `CLAUDE.md` asking agents to stay in
that folder, and the installed package holds the answer key sealed: the hidden
requirements, acceptance tests, held-out data and sample session are
compressed behind a "don't decode this" header and only unpacked in memory, or
in a temp folder while grading. That stops an agent from stumbling on the
answers. It isn't encryption, and someone who decodes it on purpose only
spoils their own practice.

## Full usage reference

Install with `uv add "git+https://github.com/aarshiagupta/onsite.git"` (then
prefix commands with `uv run`) or `uv tool install` the same URL. `start` needs
tmux and an Anthropic API key, either in `ANTHROPIC_API_KEY` or saved to
`~/.onsite/api_key`. Everything else works without one.

| Command | What it does |
|---|---|
| `onsite doctor` | Checks Python, git, tmux and your API key, and says how to fix anything missing. |
| `onsite list` | Lists scenarios and personas. |
| `onsite replay --sample` | Plays the bundled sample session. Add `--instant` to print it all at once. |
| `onsite start claims-triage --persona dana` | Starts a session in tmux. `-p marcus` or `-p priya` picks another customer, `-m 45` sets a 45-minute clock, and `--no-attach` creates it without attaching. |
| `onsite start medical-bills --persona marcus` | The same for the second scenario, with a different customer. |
| `onsite demo` | Run in your shell pane: runs your solution and the hidden checks, and the customer reacts. |
| `onsite end` | Ends the session early. The scorecard appears in the chat pane. |
| `onsite score` | Prints the scorecard for your latest session (or `onsite score <session-dir>`; `--rescore` recomputes it). |
| `onsite replay ~/.onsite/sessions/<id>` | Plays back one of your sessions. `--speed 60` plays it faster. |
| `onsite chat --headless --scenario claims-triage --persona marcus` | A plain-terminal chat with no tmux, for quick persona practice. |
