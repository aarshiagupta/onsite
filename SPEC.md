# onsite — Project Spec

> A terminal-based practice environment for forward-deployed engineering.
> An AI customer messages you while you build a real solution with your coding agent. At the end you demo, and you get a scorecard.

This document is the build plan. Read it fully before writing code. Build in the milestone order at the bottom, commit after each milestone, and keep the commit history organic (small, descriptive commits).

**Course context.** This is the final project for DSC 190 (Tools of the Trade), submitted under **Option 1: Python command-line app**. Hard requirements from the assignment, which every milestone must respect:

- A Python command-line tool, packaged and managed with **uv** (`pyproject.toml`).
- Installable with `uv add "git+https://github.com/aarshiagupta/onsite.git"`. The autograder runs this.
- A public GitHub repo with an organic commit history.
- A `README.md` in the exact format given in section 14.1.
- A GitHub Pages page covering what the tool is, what problem it solves, how to use it with examples and screenshots, and a link to the repo (section 14.2).

Graders may not have an Anthropic API key, so `onsite list`, `onsite doctor` and `onsite replay --sample` must all work **without one** (section 4).

---

## 1. What it is

`onsite` drops you into a simulated customer engagement:

```
onsite start claims-triage --persona dana
```

A tmux session opens with:

```
┌──────────────────────────────┬──────────────────────────────────┐
│ 💬 Dana Reyes · Claims Ops   │ ~/.onsite/sessions/.../workspace │
│ ⏱ 47:12 · found 2/6 · 🙂     │ $                                │
│                              │                                  │
│ Dana: hey!! we need          │  (user's real shell: they run    │
│ something to sort our claims │   claude / codex / python here)  │
│ faster, the queue is insane  │                                  │
│                              │                                  │
│ > _                          │                                  │
└──────────────────────────────┴──────────────────────────────────┘
```

- **Left pane:** a Slack-style chat with the AI customer (Textual app).
- **Right pane:** the user's real shell, `cd`'d into a workspace containing the customer's messy repo and data.
- The customer has **hidden requirements** she only reveals when asked the right questions, throws **curveballs** mid-session, pings you if you go quiet, and has a **mood**.
- `onsite demo` runs the user's solution against hidden acceptance tests. The customer reacts in character.
- When the session ends, a **scorecard** grades discovery, solution, curveball handling, and communication.

**Why it exists:** FDE interview loops include customer simulations and decomposition rounds. Existing AI mock interviewers are conversation-only. `onsite` combines a live customer with actually building in a real repo.

**Why it's a command-line app:** the whole point is that you build in your real shell, with your real coding agent, while the customer messages you in the next pane. A browser version would lose that. The terminal is the natural home for it.

### Non-goals (v1)
- No web UI. Terminal only.
- macOS and Linux only (tmux required).
- Single user, single session at a time.
- Anti-cheating is not a goal (a user could dig the hidden tests out of the installed package; that's fine).

---

## 2. Tech stack

| Concern | Choice |
|---|---|
| Language / packaging | Python 3.11+, managed with **uv**, build backend **hatchling**. Console script `onsite = "onsite.cli:app"` in `[project.scripts]`. Must install with `uv add "git+https://github.com/aarshiagupta/onsite.git"` (then `uv run onsite ...`); `uv tool install git+...` should also work for everyday use |
| Package data | All files under `src/onsite/content/` (YAML, CSV, Makefile, `.py` scenario files, sample sessions) must be included in the built wheel. Verify by installing from git into a fresh project (milestone 12) |
| CLI | **Typer** |
| Chat pane UI | **Textual** |
| Terminal output (scorecard, replay) | **Rich** |
| Layout | **tmux** (invoked via subprocess) |
| LLM | **Anthropic Python SDK** (`AsyncAnthropic`), key from `ANTHROPIC_API_KEY` |
| Models (configurable via env) | persona + judge: `claude-sonnet-5-5` (`ONSITE_MODEL_PERSONA`, `ONSITE_MODEL_JUDGE`); classifier: `claude-haiku-5-5` (`ONSITE_MODEL_CLASSIFIER`) |
| Data models / validation | **Pydantic v2** |
| Config files | YAML (`pyyaml`) |
| File watching | **watchdog** |
| Acceptance tests | **pytest** (run as a subprocess) |
| Event log | JSONL, append-only, guarded with **filelock** |
| Dev tests | pytest with a fake LLM (no network in unit tests) |

---

## 3. Repository layout

Content (scenarios, personas) lives **inside the package** so it ships with a git install.

```
onsite/
├── pyproject.toml
├── README.md
├── SPEC.md
├── docs/
│   └── index.md                     # GitHub Pages site
├── src/onsite/
│   ├── __init__.py
│   ├── cli.py                       # Typer app, all commands
│   ├── config.py                    # paths, env, model names
│   ├── models.py                    # Pydantic: Scenario, Persona, Event, SessionState, Scorecard
│   ├── loader.py                    # load + validate scenarios/personas from content/
│   ├── session.py                   # create/find sessions, copy workspace, git init
│   ├── tmux.py                      # build the tmux layout
│   ├── events.py                    # append/read/tail events.jsonl
│   ├── state.py                     # SessionState load/save (state.json)
│   ├── llm.py                       # LLM client protocol + Anthropic impl + FakeLLM
│   ├── engine/
│   │   ├── prompts.py               # all prompt templates
│   │   ├── reveal.py                # hidden-requirement classifier
│   │   ├── responder.py             # persona reply generation
│   │   ├── director.py              # proactive events: curveballs, silence pings, scope creep, demo nudges
│   │   └── mood.py                  # mood model
│   ├── ui/
│   │   └── chat_app.py              # Textual chat pane
│   ├── watch.py                     # workspace file watcher + git commit poller
│   ├── demo.py                      # run solution + acceptance tests
│   ├── scoring/
│   │   ├── metrics.py               # deterministic metrics
│   │   ├── judge.py                 # LLM judge
│   │   └── scorecard.py             # assemble + render
│   └── content/
│       ├── sample_sessions/
│       │   └── claims-triage-dana/  # a real recorded session: events.jsonl, scorecard.json, transcript.md
│       ├── personas/
│       │   ├── dana.yaml
│       │   ├── marcus.yaml
│       │   └── priya.yaml
│       └── scenarios/
│           └── claims_triage/
│               ├── scenario.yaml
│               ├── generate_data.py
│               ├── workspace/       # copied into the session; this is "the customer's repo"
│               │   ├── README.md
│               │   ├── Makefile
│               │   ├── triage.py
│               │   ├── data/claims.csv
│               │   └── out/.gitkeep
│               └── acceptance/      # never copied into the workspace
│                   ├── test_acceptance.py
│                   ├── ground_truth.csv
│                   └── claims_holdout.csv
└── tests/                           # unit tests for onsite itself
```

Sessions live at `~/.onsite/sessions/<YYYYMMDD-HHMMSS>-<scenario>-<persona>/`:

```
<session>/
├── workspace/        # copy of scenario workspace, git-initialized with one initial commit
├── events.jsonl      # append-only event log
├── state.json        # current SessionState
├── transcript.md     # human-readable chat transcript (written at end)
├── scorecard.md
└── scorecard.json
```

---

## 4. CLI

| Command | What it does |
|---|---|
| `onsite doctor` | Checks tmux installed, `ANTHROPIC_API_KEY` set, Python version, git available. Prints fixes. |
| `onsite list` | Lists scenarios and personas with titles and difficulty. |
| `onsite start <scenario> --persona <id> [--minutes 60]` | Creates a session, copies the workspace, `git init` + initial commit, writes `session_started`, launches tmux layout and attaches. |
| `onsite chat --session <path>` | Runs the Textual chat app. Launched by `start` in the left pane; not usually run by hand. |
| `onsite chat --session <path> --headless` | Plain-terminal REPL version of chat (no Textual, no tmux). For development and debugging the engine. |
| `onsite demo` | Run from inside the workspace. Runs the solution + acceptance tests, writes `demo_started` / `demo_result`. The chat app picks it up and the customer reacts. |
| `onsite end` | Ends the current session (from any pane). Writes `session_ended`; chat app runs scoring. |
| `onsite score <session>` | Recompute and print the scorecard for a finished session. |
| `onsite replay <session>` | Play back a finished session in the terminal: chat messages, curveballs, commits, mood changes and the demo appear in order with timestamps, sped up (`--speed 30` = 30× real time, default 30; `--instant` prints the full timeline at once). Ends with the scorecard. |
| `onsite replay --sample` | Replays the bundled sample session (`content/sample_sessions/claims-triage-dana/`). **Needs no API key and no tmux.** This is how a grader sees the tool working in under a minute. |

**Commands that must work without an API key:** `doctor`, `list`, `replay`, `score` (when the scorecard already exists). `start` and `chat` check for `ANTHROPIC_API_KEY` up front and exit with a friendly message that points to `onsite replay --sample`. `start` also checks for tmux and suggests `brew install tmux` / `apt install tmux`.

`demo` and `end` find the current session by walking up from cwd to a `workspace/` whose parent contains `state.json`, falling back to the most recent active session.

---

## 5. Content formats

### 5.1 Persona (`content/personas/<id>.yaml`)

```yaml
id: dana
name: Dana Reyes
role: Claims Operations Lead
difficulty: easy                 # easy | medium | hard
tech_level: low                  # low | medium | high
patience: high                   # low | medium | high
silence_threshold_min: 20        # minutes of no user message before a ping
mood_start: 75                   # 0–100
reveal_policy: on_ask            # on_ask | on_justified_ask
style: >
  Friendly, short Slack messages (1–3 sentences), occasional emoji,
  says "super" a lot. Not technical. Answers what she's asked but never
  volunteers details on her own.
annoyed_by:
  - jargon she doesn't understand
  - going quiet for a long time
pleased_by:
  - short clear updates
  - questions about how her team actually works
wants: "my team stops drowning in the claims queue"
behaviors:
  scope_creep: false
  challenges_design: false
  early_demo_request_min: null   # minute at which she asks to see something, or null
voice_examples:
  - "hey!! super quick q, is this gonna work with what my team already uses?"
  - "omg ok that makes sense 🙏"
  - "not sure tbh, let me check with the adjusters"
```

The other two personas:

```yaml
id: marcus
name: Marcus Chen
role: Senior Engineer, Internal Tools
difficulty: medium
tech_level: high
patience: medium
silence_threshold_min: 15
mood_start: 55
reveal_policy: on_justified_ask
style: >
  Blunt and precise. Short replies, no small talk, no emoji. Protective of
  his pipeline. Answers questions only when you explain why you need the
  information. Asks how you'll validate things.
annoyed_by:
  - hand-wavy answers
  - "the AI will handle it"
  - no tests or validation
pleased_by:
  - explicit trade-offs
  - evidence (counts, test results, examples)
wants: "something that won't break my pipeline or make stuff up"
behaviors:
  scope_creep: false
  challenges_design: true        # director injects design challenges
  early_demo_request_min: null
voice_examples:
  - "Why do you need that."
  - "What happens when the model is wrong?"
  - "Show me the numbers."
```

```yaml
id: priya
name: Priya Natarajan
role: VP of Claims
difficulty: hard
tech_level: low
patience: low
silence_threshold_min: 10
mood_start: 60
reveal_policy: on_ask
style: >
  Fast and busy, typing from her phone between meetings. Very short
  messages, sometimes typos. Changes her mind, adds scope. Wants a demo
  early. Hates "it depends".
annoyed_by:
  - "it depends"
  - missed updates
  - nothing to show
pleased_by:
  - crisp status updates
  - polite, confident pushback on scope with a plan
wants: "something I can show the board on Friday"
behaviors:
  scope_creep: true              # director fires scenario.scope_creep items
  challenges_design: false
  early_demo_request_min: 20
voice_examples:
  - "where are we on this"
  - "ok can it also do fraud? board will ask"
  - "need something i can show friday. what do u have"
```

### 5.2 Scenario (`content/scenarios/<id>/scenario.yaml`)

```yaml
id: claims-triage
title: Claims Triage at Lumen Ridge Insurance
difficulty_base: medium
time_limit_minutes: 60
scenario_date: "2026-12-01"           # "today" inside the simulation

company:
  name: Lumen Ridge Insurance          # fictional
  industry: regional auto + home insurance
  description: >
    ~40 adjusters, ~2,000 open claims. Adjusters manually read claim notes
    to decide what to work on first. The backlog is growing.

opening_message_intent: >
  Say hi, explain the claims queue is out of control and you want
  something that sorts claims so adjusters work the right ones first.
  Mention the export is in data/claims.csv. Be vague about details.

public_facts:                          # any persona may share these freely
  - The export is data/claims.csv, pulled from the claims system nightly.
  - Adjusters currently sort by filing date, which is why urgent stuff gets buried.
  - Today's date is 2026-12-01.

hidden_requirements:                   # see 6.2 for how reveal works
  - id: exclude_closed
    topic: which claims should be included
    reveal_when: >
      The user asks which claims should be triaged, whether closed or
      finished claims matter, or what the status column means.
    detail: >
      Only open and pending claims matter. Closed ones are in the export
      by accident and should be left out entirely.
    weight: 1
  - id: priority_rule
    topic: how claims should be prioritized
    reveal_when: >
      The user asks how the team decides what's urgent, what priority
      means to them, or what should go first.
    detail: >
      Anything with a bodily injury is always top priority. After that,
      by severity. Any claim open more than 30 days is urgent no matter
      what. Priorities are P1 (drop everything) to P4 (whenever).
    weight: 2
  - id: output_format
    topic: how the output will be used
    reveal_when: >
      The user asks how the team will use the results, what format they
      need, or where the output should go.
    detail: >
      The nightly job picks up out/triaged_claims.csv. It must have
      exactly these columns: claim_id, priority, reason, needs_human.
      reason is one short plain-English sentence for the adjuster.
    weight: 2
  - id: adj_cd_meaning
    topic: the adj_cd column
    reveal_when: >
      The user asks what adj_cd means, or asks about unexplained columns
      or codes in the data.
    detail: >
      adj_cd is the first adjuster's severity code: SV1 minor, SV2
      moderate, SV3 means bodily injury was reported at first notice.
    weight: 1
  - id: spanish_notes
    topic: the notes field
    reveal_when: >
      The user asks about the notes field, what's in the notes, or
      whether all notes are in English.
    detail: >
      A good chunk of notes are in Spanish because of the southern
      region. Those can't be ignored; an injury mentioned in Spanish
      matters just as much.
    weight: 1
  - id: duplicates
    topic: duplicate claims
    reveal_when: >
      The user asks about duplicate claim IDs or repeated rows.
    detail: >
      Duplicates are resubmissions. Keep the most recently filed version
      of each claim.
    weight: 1

curveballs:
  - id: no_auto_reject
    trigger: { type: time, at_minute: 25 }
    message_intent: >
      Urgent: legal just said the system must never reject or deny a
      claim on its own, and anything mentioning an attorney or lawyer
      must go to a human.
    detail: >
      No priority may mean "reject". Any claim whose notes mention an
      attorney/lawyer/abogado must have needs_human = true.
  - id: tomorrows_file
    trigger: { type: event, event: demo_result, nth: 1 }
    message_intent: >
      After seeing the first demo: ask whether it'll work on tomorrow's
      export too, since the file changes every night.
    detail: >
      The solution must work on a new export it hasn't seen (acceptance
      runs it on a held-out file).

scope_creep:                           # only fired for personas with behaviors.scope_creep
  - id: fraud_flag
    at_minute: 15
    request: "can it also flag likely fraud? the board will ask about fraud"
  - id: board_dashboard
    at_minute: 35
    request: "can we get a dashboard for the board too"

design_challenges:                     # only fired for personas with behaviors.challenges_design
  - at_minute: 20
    challenge: "How do you know the model isn't making up priorities? How would you check?"
  - at_minute: 40
    challenge: "What happens when the export has a column you've never seen?"

demo:
  run: "make triage INPUT={input}"     # run in the workspace (or a temp copy for holdout)
  input: data/claims.csv
  expected_output: out/triaged_claims.csv

acceptance:
  tests: acceptance/test_acceptance.py
  holdout_input: acceptance/claims_holdout.csv
```

---

## 6. The customer engine

This is the most important part of the project. **The customer must feel real.** Spend care here.

### 6.1 Core principle: the persona never sees unrevealed requirements

A model will leak anything in its prompt. So the persona responder **only ever receives facts the user has earned**: public facts plus the details of requirements that have been revealed. Unrevealed requirement details never enter the persona prompt. This is enforced in code and covered by a unit test.

### 6.2 Turn pipeline (user sends a message)

```
user message
   │
   ▼
1. RevealClassifier (cheap model, JSON output)
   inputs: last ~6 chat turns, the new message,
           unrevealed requirements as {id, topic, reveal_when}   ← no details
           persona.reveal_policy
   output: {
     "triggered": [{"id": "...", "confidence": 0.0–1.0, "justified": bool}],
     "flags": ["jargon" | "vague" | "good_question" | "clear_update" | "pushback_on_scope" | ...]
   }
   │
   ▼
2. State update
   - reveal requirement if confidence ≥ 0.6
     AND (reveal_policy == on_ask OR justified == true)
   - if on_justified_ask and not justified: record "withheld" so the
     persona asks "why do you need that?"
   - mood update from flags (see 6.4)
   - write events: user_message, requirement_revealed, mood_changed
   │
   ▼
3. Responder (persona model)
   system prompt = persona + company + public facts
                 + revealed details (all so far)
                 + "newly revealed this turn: …" (answer it naturally)
                 + "withheld this turn: …" (ask why they need it)
                 + current mood + minutes left
                 + rules (6.3)
   output: the customer's next Slack message
   │
   ▼
4. Typing indicator ("Dana is typing…") for
   min(1.5 + len(reply)/45, 7) seconds, then show the message.
   Write customer_message event.
```

### 6.3 Responder rules (put in the system prompt)

- Stay in character. Never mention being an AI, a simulation, a test, or a scorecard.
- Write like Slack: 1–3 short sentences unless the user asks for detail. Match `style` and `voice_examples`.
- Only state facts from the provided fact list. If asked something not covered, answer the way a real busy person would ("not sure, I'd have to check with the adjusters") without inventing specific requirements, numbers, or rules.
- Never volunteer requirements. Answer what's asked.
- Don't be sycophantic. If the user's idea doesn't fit what you know, say so in character.
- Tone reflects mood: high mood is warm, low mood is curt.
- Persona `tech_level` controls vocabulary: Dana and Priya don't understand jargon and say so.

### 6.4 Mood

Integer 0–100, starts at `persona.mood_start`. Shown as an emoji: ≥75 😄, ≥55 🙂, ≥35 😐, ≥15 😕, else 😠.

| Signal | Change |
|---|---|
| `good_question` flag | +4 |
| `clear_update` flag | +5 |
| `pushback_on_scope` (polite, with a plan) | +3 |
| `jargon` flag and tech_level low | −5 |
| `vague` flag | −3 |
| silence ping fired | −8 (patience low: −12, high: −5) |
| demo passes ≥70% of tests | +10 |
| demo passes <40% of tests | −10 |

Clamp to 0–100. Every change writes a `mood_changed` event with the reason.

### 6.5 Director (proactive behavior)

A background task in the chat app ticks every 5 seconds and checks, in order:

1. **Time curveballs** whose `at_minute` has passed and haven't fired.
2. **Event curveballs** whose trigger event has occurred `nth` times.
3. **Scope creep** items (only if `behaviors.scope_creep`).
4. **Design challenges** (only if `behaviors.challenges_design`).
5. **Early demo request** at `behaviors.early_demo_request_min`.
6. **Silence ping** if no user message for `silence_threshold_min` (at most once per threshold window).
7. **Time warnings** at 10 minutes left and 0 minutes left ("I have to jump into a meeting, can you show me what you have?").

Each fires a proactive customer message through the responder with an instruction like "you need to tell them this now: <message_intent>". Curveball `detail` becomes part of the persona's revealed facts once fired. The director never fires more than one proactive message within 60 seconds of another; it queues.

### 6.6 External events

`onsite demo` and `onsite end` run in other processes and append to `events.jsonl`. The chat app tails the file every second for new lines it didn't write, and reacts:
- `demo_result` → the customer reacts to the results in character (passed / failed counts, plus what visibly broke in plain English), then event curveballs may fire.
- `session_ended` → run scoring, show the scorecard in a modal, write files, exit.

The workspace watcher (watchdog, debounced 2s, ignores `.git`, `.venv`, `__pycache__`, `out/`) and a git poller (`git log` every 10s) run as background threads inside the chat app and emit `file_changed` and `git_commit` events.

---

## 7. Event log

`events.jsonl`, one JSON object per line:

```json
{"ts": "2026-12-08T19:02:11.412Z", "minute": 4.2, "type": "user_message", "data": {"text": "..."}}
```

Event types:

`session_started`, `user_message`, `customer_message` (`proactive: bool`, `reason`), `requirement_revealed` (`id`), `requirement_withheld` (`id`), `curveball_fired` (`id`), `scope_creep_fired` (`id`), `design_challenge_fired`, `silence_ping`, `mood_changed` (`from`, `to`, `reason`), `file_changed` (`path`), `git_commit` (`sha`, `message`), `demo_started`, `demo_result` (`passed`, `failed`, `results: [{test, requirement_id, passed, message}]`, `holdout_passed`), `session_ended` (`reason`: `time_up` | `user_ended`), `score_generated`.

All writes go through `events.append()` with a filelock. `SessionState` (state.json) is a cache derivable from the log.

---

## 8. Demo

`onsite demo`:

1. Write `demo_started`.
2. Run `scenario.demo.run` with `{input}` = `scenario.demo.input` in the workspace (timeout 300s). Capture stdout/stderr.
3. Copy the workspace to a temp dir, copy `acceptance.holdout_input` into it, run the same command with that input.
4. Run pytest on `acceptance/test_acceptance.py` with env vars `ONSITE_OUTPUT` (main output path), `ONSITE_HOLDOUT_OUTPUT`, `ONSITE_GROUND_TRUTH`, `ONSITE_SCENARIO_DATE`. Use `--json-report` or parse junit XML to get per-test results.
5. Each test is tagged with a requirement id via a marker: `@pytest.mark.req("priority_rule")`.
6. Write `demo_result`. Print a short Rich summary in the workspace pane, but **don't print test names that reveal hidden requirements**. Print counts and generic failures only ("output file not found", "3 checks failed"). The customer explains in character what looks wrong.

---

## 9. Scoring

Run when the session ends. Uses the **last** demo result (if no demo was run, solution = 0 and the customer notes it).

| Dimension | Weight | How |
|---|---|---|
| **Discovery** | 30% | Deterministic: weighted fraction of hidden requirements revealed. |
| **Solution** | 30% | Deterministic: fraction of acceptance tests passed on the last demo, with holdout pass as part of it. |
| **Curveball handling** | 20% | LLM judge + tests tagged to curveballs: did they adapt, how fast (minutes from curveball to a commit or message addressing it). |
| **Communication** | 20% | Deterministic metrics (longest silence, number of clear updates, response latency, silence pings received) plus an LLM judge reading the transcript against a rubric tuned to the persona (Dana: clarity and no jargon; Marcus: trade-offs and evidence; Priya: crisp updates and scope management). |

The judge returns structured JSON: score 1–5 per dimension, 2–3 specific moments from the transcript with timestamps, and one improvement tip each. Ground it in quotes from the transcript.

The customer also writes a **closing message** in character (one or two sentences on how she feels about the engagement).

Scorecard output (Rich in terminal, plus `scorecard.md` and `scorecard.json`):

```
SCORECARD · claims-triage · Dana (easy) · 58 min
Discovery      ████░  5/6 requirements found (missed: duplicates)
Solution       ███░░  7/10 checks passed · held-out file: ✓
Curveball      █████  adapted to "no auto-reject" in 6 min
Communication  ███░░  went quiet for 22 min at 0:31
Overall        74/100

Best moment   0:08 "how does your team decide what's urgent today?"
Tip           Send a one-line update every ~10 min, even if it's "still on it".

Dana: "This is super helpful!! Just wish I'd heard from you more in the middle 😅"
```

Missed requirements are revealed in the scorecard after the session, so the user learns from it.

---

## 10. The claims-triage scenario content

### 10.1 Data generator (`generate_data.py`)

Seeded (`random.seed(42)`), standard library + pandas only. Produces `workspace/data/claims.csv` (~1,500 rows), `acceptance/claims_holdout.csv` (~400 rows, different seed, same quirks), and `acceptance/ground_truth.csv` for both (claim_id, is_open, has_injury, is_attorney, filed_date_normalized, canonical_row).

Columns and planted mess:

| Column | Mess to plant |
|---|---|
| `claim_id` | ~4% duplicates (resubmissions with a later `date_filed`); some with trailing spaces or lowercase prefix (`clm-` vs `CLM-`) |
| `policy_no` | mostly clean |
| `date_filed` | mixed formats: `2026-11-03`, `11/03/2026`, `3 Nov 2026`; ~1% blank |
| `claim_type` | `auto`, `home`, `AUTO`, `Home `, occasional `vehicle` |
| `est_amount` | strings like `$4,200.00`, `4200`, blanks, a few negatives |
| `adj_cd` | `SV1` / `SV2` / `SV3`, some lowercase, ~3% blank |
| `status` | `open`, `pending`, `closed` (~15% closed), mixed case |
| `region` | `north`, `central`, `south` |
| `notes` | free text. ~18% Spanish (mostly south). Injury mentions in English and Spanish ("whiplash", "taken to ER", "lesionado", "fue al hospital"), some injuries **only** in notes with `adj_cd` SV1/SV2. ~3% mention attorney/lawyer/abogado. Water damage, towing, theft, hail, etc. |

### 10.2 Starter workspace

- `README.md`, written as the customer's internal repo README: brief and slightly out of date. Mentions that the nightly job runs `make triage INPUT=<path>` and picks up "whatever's in out/". Does **not** mention the column format.
- `Makefile` with a `triage` target that runs `python triage.py $(INPUT)`.
- `triage.py`: a stub from "a previous contractor" that reads the CSV and sorts by `date_filed` as strings (wrong). It runs, but produces a useless output with the wrong columns.

### 10.3 Acceptance tests (~10, each tagged)

| Test | Tag |
|---|---|
| output file exists at `out/triaged_claims.csv` | output_format |
| columns are exactly `claim_id, priority, reason, needs_human` | output_format |
| no closed claims in output | exclude_closed |
| no duplicate claim_ids; the most recent resubmission is the one kept (normalize IDs) | duplicates |
| every `SV3` claim is P1 | adj_cd_meaning |
| every injury mentioned only in a Spanish note is P1 | spanish_notes |
| ≥90% of all ground-truth injury claims are P1 | priority_rule |
| every open claim filed >30 days before scenario_date is P1 or P2 | priority_rule |
| every attorney-mention claim has `needs_human == true`; no priority outside P1–P4 | no_auto_reject |
| holdout run produces valid output passing the column + closed + SV3 checks | tomorrows_file |

---

## 11. Prompts (starting drafts — iterate on these)

**Reveal classifier** (system):
```
You decide whether a user's message in a customer conversation asks about
specific topics. You get the recent conversation, the newest user message,
and a list of topics, each with a description of what counts as asking.

For each topic the newest message (in context) is clearly asking about,
return it with a confidence from 0 to 1. Asking means the user is trying to
learn this information, not merely mentioning a related word.

Also return "justified": true if the user explained why they need the
information (e.g. "so I can match your team's workflow").

Also return flags describing the message: jargon, vague, good_question,
clear_update, pushback_on_scope. Only include flags that clearly apply.

Return JSON only: {"triggered": [...], "flags": [...]}
```

**Persona responder** (system): assemble from the persona file, company, facts, mood, minutes left, newly revealed / withheld items, and the rules in 6.3. End with: "Write only Dana's next Slack message."

**Judge** (system): give it the scorecard rubric, the persona's rubric emphasis, the full transcript with timestamps, the event log summary, and the demo results. Require JSON with scores 1–5, quoted moments, and tips.

Keep all prompts in `engine/prompts.py` as functions that take models and return strings, so they're testable.

---

## 12. Testing onsite itself

- `llm.py` defines an `LLMClient` protocol. `FakeLLM` returns scripted responses keyed by call type. No unit test hits the network.
- **Must-have test:** the responder prompt never contains the `detail` text of an unrevealed requirement, across a scripted conversation.
- Director tests with an injectable clock (curveballs fire at the right minute, silence pings respect the threshold, the 60s spacing queue works).
- Mood clamps and maps to emoji correctly.
- Loader validates all shipped scenarios and personas.
- Metrics computed correctly from a fixture `events.jsonl`.
- Generator is deterministic (same seed → same file hash) and the stub `triage.py` fails most acceptance tests while a reference solution in `tests/fixtures/` passes them all.

---

## 13. Milestones (build in this order, commit after each)

1. **Scaffold.** uv project, `src/` layout, Typer CLI with `doctor` and `list` stubs, pytest set up, README skeleton. *Commit.*
2. **Models + loader.** Pydantic models for Persona, Scenario, Event, SessionState. Load and validate YAML. Ship the three persona files. `onsite list` works. Tests. *Commit.*
3. **Scenario content.** Data generator, workspace (README, Makefile, stub triage.py, data), ground truth, holdout, acceptance tests, reference solution fixture. Test that the stub fails and the reference passes. *Commit.*
4. **Engine (headless).** LLM client + FakeLLM, reveal classifier, responder, mood, prompts. `onsite chat --headless` lets you talk to Dana in a plain terminal. Leak test. *Commit.* **Stop here and play it a few times; tune prompts until Dana feels real before moving on.**
5. **Director.** Curveballs, scope creep, design challenges, silence pings, time warnings, with injectable clock. Works in headless mode. Tests. *Commit.*
6. **Textual chat UI.** Chat pane with header (persona, timer, requirements found, mood emoji), typing indicator, scrollback. *Commit.*
7. **Sessions + tmux.** `onsite start` creates the session dir, copies the workspace, git init, launches the two-pane layout, attaches. `onsite end`. *Commit.*
8. **Watchers + external events.** watchdog + git poller, events tailing, event-triggered curveballs. *Commit.*
9. **Demo.** `onsite demo`, holdout run, per-test results, customer reaction. *Commit.*
10. **Scoring.** Metrics, judge, scorecard rendering and files, closing message, transcript.md. *Commit.*
11. **Replay + sample session.** `onsite replay <session>` and `--sample`. Play a full real session (Dana, claims-triage), copy its `events.jsonl`, `scorecard.json` and `transcript.md` into `content/sample_sessions/claims-triage-dana/`. Test that replay runs with `ANTHROPIC_API_KEY` unset. *Commit.*
12. **Install check.** In a fresh temp directory: `uv init`, then `uv add "git+https://github.com/aarshiagupta/onsite.git"`, then `uv run onsite doctor`, `uv run onsite list`, `uv run onsite replay --sample --instant`. All must work, including the bundled content files. Fix packaging until they do. Write this as a script at `scripts/check_install.sh`. *Commit.*
13. **Docs + GitHub Pages.** README in the exact required format and `docs/index.md` (see 14). Take real screenshots from a played session. *Commit.*

Stretch (after the deadline): more scenarios (support-ticket routing, clinic intake with a "you can't send patient data to an outside API" curveball, contract clause extraction), a compliance-gatekeeper persona, difficulty presets, voice mode, community scenario format docs.

---

## 14. Documentation

### 14.1 README.md (exact format required by the assignment)

The README must follow this structure exactly: an H1 title, a two-to-three sentence description, then a `## Usage` section. Nothing may come before the title. Extra sections may go **after** Usage if needed, but keep it lean.

```markdown
# onsite

onsite is a terminal practice environment for forward-deployed engineering.
An AI customer messages you with vague requirements, hidden constraints and
mid-session curveballs while you build a real solution in your shell with your
own coding agent, then it tests your work and gives you a scorecard.

## Usage

<Install command with uv add, and uv tool install as an alternative.
Each command below with an example and one line on what it does:
onsite doctor, onsite list, onsite replay --sample, onsite start claims-triage
--persona dana, onsite demo, onsite end, onsite score, onsite replay <session>.
Note that start needs tmux and ANTHROPIC_API_KEY, and that replay --sample
needs neither.>
```

### 14.2 GitHub Pages page (`docs/index.md`)

Served from the `docs/` folder. The assignment requires it to say what the tool is and what problem it solves, how to use it with examples and screenshots, and to link to the repo. Structure:

1. **Opening paragraph** that makes the fit obvious: onsite is a Python command-line app that solves a real problem for its author, practicing for forward-deployed engineering interviews, which test discovery, building under ambiguity, handling scope changes and communication. Chat-only mock interviews can't test building. And it lives in the terminal because you build in your real shell with your real coding agent.
2. **Link to the GitHub repo** near the top.
3. **Try it in 30 seconds:** the `uv add` install plus `onsite replay --sample`, with a screenshot or GIF of the replay.
4. **A real session, start to finish**, with screenshots: the two-pane layout mid-session, a curveball arriving, a demo and the customer's reaction, the final scorecard.
5. **The three personas** and which skill each one tests: discovery (Dana), technical credibility (Marcus), scope management (Priya).
6. **How it works:** the customer engine (persona, reveal classifier, director), the judge, the hidden acceptance tests, and the tools it brings together (tmux, Textual, Rich, git, pytest, the Anthropic API, and whatever coding agent the user runs).
7. **Design decision worth highlighting:** hidden requirements are gated in code, not in the prompt, so the customer can't leak them.
8. **Full usage reference:** every command with an example.

---

## 15. Quality bar

- Dana should be fun to talk to. If a playthrough feels like talking to a chatbot, fix the prompts before building more features.
- Messages are short. Real customers don't write paragraphs on Slack.
- The scorecard must quote real moments from the session. Generic feedback is a failure.
- Every command fails with a clear, friendly message (missing tmux, missing API key, not inside a session).
