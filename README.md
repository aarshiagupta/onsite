# onsite

onsite is a terminal practice environment for forward-deployed engineering.
An AI customer messages you with vague requirements, hidden constraints and
mid-session curveballs while you build a real solution in your shell with your
own coding agent, then it tests your work and gives you a scorecard.

## Usage

Install into a uv project:

```
uv add "git+https://github.com/aarshiagupta/onsite.git"
uv run onsite --help
```

Or install it as a standalone tool:

```
uv tool install "git+https://github.com/aarshiagupta/onsite.git"
```

```
onsite doctor    # check that tmux, git, Python and ANTHROPIC_API_KEY are ready
onsite list      # list scenarios and personas
```

More commands (`start`, `demo`, `end`, `score`, `replay`) are on the way.
