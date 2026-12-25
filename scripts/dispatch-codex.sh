#!/usr/bin/env bash
# Safe POSIX/Bash dispatcher for Codex CLI (blind_review / track_dev / final_gate).
set -euo pipefail

WORKSPACE="${1:-.}"
MODE="${2:-final_gate}"
MODEL="${3:-gpt-6.3-astra}"
EFFORT="${4:-xhigh}"
INCLUDE_GLOBS="${5:-server/**/*.py,web/src/**/*.ts,web/src/**/*.tsx}"
OUT_REPORT="${6:-/tmp/codex_hub_${MODE}_report.md}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STDIN_FILE="$(mktemp)"
trap 'rm -f "$STDIN_FILE"' EXIT

PROMPT="Perform a strict audit for P0/P1 release blockers. End with exact lines:
P0_COUNT: <int>
P1_COUNT: <int>
GATE_VERDICT: PASS|FAIL"

if [[ "$MODE" == "track_dev" ]]; then
  printf '%s\n' "$PROMPT" > "$STDIN_FILE"
  codex exec --skip-git-repo-check -C "$WORKSPACE" -m "$MODEL" --effort "$EFFORT" --approve-for-me -o "$OUT_REPORT" - < "$STDIN_FILE"
else
  python3 "$SCRIPT_DIR/bundle_gate.py" --workspace "$WORKSPACE" --out "$STDIN_FILE" --include "$INCLUDE_GLOBS" --header "$PROMPT"
  codex exec --skip-git-repo-check -C "$WORKSPACE" -s read-only --no-subagents -m "$MODEL" --effort "$EFFORT" -o "$OUT_REPORT" - < "$STDIN_FILE"
fi

cat "$OUT_REPORT"
