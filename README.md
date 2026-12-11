# onsite

onsite is a terminal practice environment for forward-deployed engineering.
An AI customer messages you with vague requirements, hidden constraints and
mid-session curveballs while you build a real solution in your shell with your
own coding agent, then it tests your work and gives you a scorecard.

## Usage

Install it into a uv project (then run commands with `uv run onsite ...`):

```
uv add "git+https://github.com/aarshiagupta/onsite.git"
```

Or install it as a standalone tool (then run `onsite ...` directly):

```
uv tool install "git+https://github.com/aarshiagupta/onsite.git"
```

Watch a recorded session first. This needs no API key and no tmux (it plays a
full claims-triage session, so it gives that scenario's answers away):

```
onsite replay --sample           # play back a full sample session, ending with its scorecard
onsite replay --sample --instant # print the whole timeline at once
```

Check your setup and see what's available:

```
onsite doctor   # check Python, git, tmux and your API key, with fixes for anything missing
onsite list     # list the scenarios and the customer personas you can practice with
```

Play a session. `start` needs tmux and an Anthropic API key, either
`export ANTHROPIC_API_KEY=...` or saved to `~/.onsite/api_key`:

```
onsite start claims-triage --persona dana        # open tmux: customer chat on the left, your shell on the right
onsite start claims-triage --persona marcus -m 45 # a harder customer, with a 45-minute clock
onsite start medical-bills --persona priya       # another scenario, with the hardest customer (`onsite list` shows all four)
onsite start claims-triage --remix               # same kinds of traps, different details (good after the sample)
onsite start claims-triage --seed 4242           # play a specific remix again
```

In the right pane, build the solution however you like (by hand or with your own
coding agent), commit as you go, and use:

```
onsite demo   # run your solution and the hidden acceptance checks; the customer reacts in chat
onsite end    # end the session early; the scorecard appears in the chat pane
```

Afterwards:

```
onsite score                                      # print the scorecard for your latest session
onsite replay ~/.onsite/sessions/<session-id>     # play back one of your own sessions (30x by default)
onsite replay ~/.onsite/sessions/<session-id> --speed 60
```
