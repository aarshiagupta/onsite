#!/usr/bin/env bash
# Make a finished session the bundled sample that `onsite replay --sample` plays.
#   scripts/update_sample.sh ~/.onsite/sessions/<session-id>
set -euo pipefail

src="${1:?usage: scripts/update_sample.sh <session-dir>}"
dest="$(cd "$(dirname "$0")/.." && pwd)/src/onsite/content/sample_sessions/claims-triage-dana"

for f in events.jsonl scorecard.json transcript.md; do
  [[ -f "$src/$f" ]] || { echo "missing $src/$f (score the session first: onsite score $src)"; exit 1; }
done
grep -q '"persona":"dana"' "$src/events.jsonl" && grep -q '"scenario":"claims-triage"' "$src/events.jsonl" \
  || { echo "the sample must be a claims-triage session with Dana"; exit 1; }

# The sample is public: refuse anything that would publish a local path.
if grep -l -E "/Users/|/home/|/private/" "$src/events.jsonl" "$src/scorecard.json" "$src/transcript.md"; then
  echo "^ these files contain local paths; edit them out before bundling"; exit 1
fi

mkdir -p "$dest"
cp "$src/events.jsonl" "$src/scorecard.json" "$src/transcript.md" "$dest/"
echo "Sample updated. Check it with: uv run onsite replay --sample --instant"
