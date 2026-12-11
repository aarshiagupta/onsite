#!/usr/bin/env bash
# Install onsite from GitHub into a brand-new uv project, the way a grader would,
# and run every command that must work without an API key.
#   scripts/check_install.sh            # installs from main
#   ONSITE_REF=<branch|tag|sha> scripts/check_install.sh
#   CHECK_PYTHON=3.12 scripts/check_install.sh   # another Python (default: 3.10,
#                                               # the oldest we support and what
#                                               # the course autograder runs)
set -euo pipefail

repo="git+https://github.com/aarshiagupta/onsite"
python="${CHECK_PYTHON:-3.10}"
[[ -n "${ONSITE_REF:-}" ]] && repo="$repo@$ONSITE_REF"

dir="$(mktemp -d)"
trap 'rm -rf "$dir"' EXIT
cd "$dir"

# Behave like a fresh machine: no key, no existing sessions, no outer virtualenv.
unset ANTHROPIC_API_KEY VIRTUAL_ENV
export ONSITE_HOME="$dir/onsite-home"

step() { printf '\n\033[1m== %s\033[0m\n' "$*"; }

step "uv init (Python $python)"
uv init -q --python "$python" --name onsite-install-check
step "uv add $repo"
uv add -q --refresh-package onsite "$repo"

step "onsite doctor"
uv run onsite doctor
step "onsite list"
uv run onsite list
step "onsite replay --sample --instant"
out="$(uv run onsite replay --sample --instant)"
echo "$out"
grep -q "SCORECARD" <<<"$out" || { echo "replay did not reach the scorecard"; exit 1; }

step "the answer key is sealed"
pkg="$(uv run python -c 'import onsite, os; print(os.path.dirname(onsite.__file__))')"
leaks="$(find "$pkg/content" -type f ! -name '*.sealed' \( -name scenario.yaml -o -name generate_data.py \
  -o -path '*/acceptance/*' -o -path '*/sample_sessions/*' \))"
[[ -z "$leaks" ]] || { echo "plain answer-key files were installed:"; echo "$leaks"; exit 1; }
echo "ok: $(find "$pkg/content" -name '*.sealed' | wc -l | tr -d ' ') sealed files, no plain ones"

printf '\n\033[32m✓ install check passed\033[0m (%s)\n' "$repo"
