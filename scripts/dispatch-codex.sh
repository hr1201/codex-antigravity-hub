#!/usr/bin/env bash
# Safe POSIX/Bash dispatcher for Codex CLI (blind_review / track_dev / final_gate) with visual -i validation & authoritative verdict exit codes.
set -euo pipefail

WORKSPACE="."
MODE="final_gate"
MODEL="gpt-6.3-astra"
EFFORT="xhigh"
INCLUDE_GLOBS="server/**/*.py,scripts/**,web/src/**/*.ts,web/src/**/*.tsx,web/src/**/*.mjs,.github/workflows/*.yml"
OUT_REPORT=""
PROMPT=""
PROMPT_FILE=""
GIT_REF=""
RAW_SHOTS=()

if [[ $# -gt 0 && "${1:-}" == --* ]]; then
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --workspace) WORKSPACE="$2"; shift 2 ;;
      --mode) MODE="$2"; shift 2 ;;
      --model) MODEL="$2"; shift 2 ;;
      --effort) EFFORT="$2"; shift 2 ;;
      --include) INCLUDE_GLOBS="$2"; shift 2 ;;
      --out) OUT_REPORT="$2"; shift 2 ;;
      --prompt) PROMPT="$2"; shift 2 ;;
      --prompt-file) PROMPT_FILE="$2"; shift 2 ;;
      --git-ref) GIT_REF="$2"; shift 2 ;;
      --screenshot) RAW_SHOTS+=("$2"); shift 2 ;;
      *) echo "ERROR: Unknown argument: $1" >&2; exit 2 ;;
    esac
  done
else
  WORKSPACE="${1:-.}"
  MODE="${2:-final_gate}"
  MODEL="${3:-gpt-6.3-astra}"
  EFFORT="${4:-xhigh}"
  INCLUDE_GLOBS="${5:-server/**/*.py,scripts/**,web/src/**/*.ts,web/src/**/*.tsx,web/src/**/*.mjs,.github/workflows/*.yml}"
  OUT_REPORT="${6:-}"
  SCREENSHOTS_CSV="${7:-}"
  if [[ -n "$SCREENSHOTS_CSV" ]]; then
    IFS=',' read -r -a CSV_ARR <<< "$SCREENSHOTS_CSV"
    for raw_img in "${CSV_ARR[@]}"; do
      img="${raw_img#"${raw_img%%[![:space:]]*}"}"
      img="${img%"${img##*[![:space:]]}"}"
      [[ -n "$img" ]] && RAW_SHOTS+=("$img")
    done
  fi
  if [[ $# -gt 7 ]]; then
    PROMPT="${8:-}"
  fi
fi

case "$MODE" in
  blind_review|track_dev|final_gate) ;;
  *) echo "ERROR: Invalid mode '$MODE' (expected blind_review, track_dev, or final_gate)." >&2; exit 2 ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="${PYTHON:-python3}"
CODEX_BIN="${CODEX_BIN:-codex}"
RUN_TMP="$(mktemp -d "${TMPDIR:-/tmp}/codex_hub.XXXXXX")"
chmod 700 "$RUN_TMP"
trap 'rm -rf "$RUN_TMP"' EXIT

STDIN_FILE="$RUN_TMP/bundle.txt"
HEADER_FILE="$RUN_TMP/header.txt"
RUN_LOG="$RUN_TMP/codex.log"
PRIVATE_REPORT="$RUN_TMP/report.md"
VAL_OUT="$RUN_TMP/validated_shots.txt"

if [[ -z "$OUT_REPORT" ]]; then
  REPORT_DIR="$(mktemp -d "${TMPDIR:-/tmp}/codex_hub_${MODE}_report.XXXXXX")"
  chmod 700 "$REPORT_DIR"
  OUT_REPORT="$REPORT_DIR/report.md"
fi

# R7-P1-06: Resolve workspace directory ONCE before delegating screenshot resolution!
WORKSPACE="$(cd "$WORKSPACE" && pwd)"

# P1-08 (R5), R6-P1-11 & R7-P1-12: Decode & normalize effective prompt (rejecting BOM-only & Unicode whitespace under any locale!)
if [[ -n "$PROMPT_FILE" ]]; then
  if [[ ! -f "$PROMPT_FILE" ]]; then
    echo "ERROR: Prompt file not found: $PROMPT_FILE" >&2
    exit 2
  fi
  cp "$PROMPT_FILE" "$HEADER_FILE"
elif [[ -n "$PROMPT" ]]; then
  printf '%s\n' "$PROMPT" > "$HEADER_FILE"
else
  : > "$HEADER_FILE"
fi

PROMPT_CHECK_RC=0
"$PYTHON_BIN" "$SCRIPT_DIR/verify_gate.py" --check-prompt "$HEADER_FILE" || PROMPT_CHECK_RC=$?
if [[ "$PROMPT_CHECK_RC" -eq 0 ]]; then
  :
elif [[ "$PROMPT_CHECK_RC" -eq 3 ]]; then
  if [[ "$MODE" == "track_dev" ]]; then
    echo "ERROR: track_dev mode requires a non-empty development brief via --prompt or --prompt-file." >&2
    exit 2
  elif [[ "$MODE" == "blind_review" ]]; then
    cat > "$HEADER_FILE" <<'HUB_BLIND_EOF'
Perform a read-only architectural blind review of the design/code. Identify edge cases, race conditions, and missing invariants. Advisory only (non-gating).
HUB_BLIND_EOF
  else
    cat > "$HEADER_FILE" <<'HUB_GATE_EOF'
Perform a strict Final Code & Visual Gate audit for P0/P1 release blockers. End with exact contiguous footer lines:
P0_COUNT: <int>
P1_COUNT: <int>
GATE_VERDICT: PASS|FAIL
HUB_GATE_EOF
  fi
else
  echo "ERROR: Prompt validation failed (exit $PROMPT_CHECK_RC)." >&2
  exit 2
fi

# P1-06 (R5), R6-P1-05 & R7-P1-06: Pass raw screenshot paths unmodified to shared validator against resolved $WORKSPACE!
IMG_ARGS=()
VERIFY_SHOT_ARGS=()
if [[ ${#RAW_SHOTS[@]} -gt 0 ]]; then
  VAL_ARGS=("$SCRIPT_DIR/verify_gate.py" --validate-images --workspace "$WORKSPACE")
  for img in "${RAW_SHOTS[@]}"; do
    VAL_ARGS+=(--screenshot "$img")
  done
  "$PYTHON_BIN" "${VAL_ARGS[@]}" > "$VAL_OUT"
  RESOLVED_COUNT=0
  while IFS= read -r abs_img || [[ -n "$abs_img" ]]; do
    abs_img="${abs_img%$'\r'}"
    [[ -z "$abs_img" ]] && continue
    IMG_ARGS+=(-i "$abs_img")
    VERIFY_SHOT_ARGS+=(--screenshot "$abs_img")
    RESOLVED_COUNT=$((RESOLVED_COUNT + 1))
  done < "$VAL_OUT"
  if [[ "$RESOLVED_COUNT" -ne "${#RAW_SHOTS[@]}" ]]; then
    echo "ERROR: Validated screenshot count ($RESOLVED_COUNT) did not match requested (${#RAW_SHOTS[@]})." >&2
    exit 2
  fi
  if [[ "$MODE" == "final_gate" ]] && ! grep -q "VISUAL_GATE" "$HEADER_FILE"; then
    printf '\n[Visual Evidence Gate] Inspect all attached screenshots (-i) and confirm with an explicit line: VISUAL_GATE: PASS (or VISUAL_GATE: FAIL).\n' >> "$HEADER_FILE"
  fi
fi

# R6-P1-10: Receive authoritative CLI output in fresh private $PRIVATE_REPORT before verifying or copying to $OUT_REPORT!
if [[ "$MODE" == "track_dev" ]]; then
  cp "$HEADER_FILE" "$STDIN_FILE"
  if [[ ${#IMG_ARGS[@]} -gt 0 ]]; then
    "$CODEX_BIN" exec --skip-git-repo-check -C "$WORKSPACE" -m "$MODEL" --effort "$EFFORT" --approve-for-me "${IMG_ARGS[@]}" -o "$PRIVATE_REPORT" - < "$STDIN_FILE" > "$RUN_LOG" 2>&1 || { cat "$RUN_LOG" >&2; exit 1; }
  else
    "$CODEX_BIN" exec --skip-git-repo-check -C "$WORKSPACE" -m "$MODEL" --effort "$EFFORT" --approve-for-me -o "$PRIVATE_REPORT" - < "$STDIN_FILE" > "$RUN_LOG" 2>&1 || { cat "$RUN_LOG" >&2; exit 1; }
  fi
else
  BUNDLE_ARGS=("$SCRIPT_DIR/bundle_gate.py" --workspace "$WORKSPACE" --out "$STDIN_FILE" --include "$INCLUDE_GLOBS" --header-file "$HEADER_FILE")
  if [[ -n "$GIT_REF" ]]; then
    BUNDLE_ARGS+=(--git-ref "$GIT_REF")
  fi
  "$PYTHON_BIN" "${BUNDLE_ARGS[@]}"
  if [[ ${#IMG_ARGS[@]} -gt 0 ]]; then
    "$CODEX_BIN" exec --skip-git-repo-check -C "$WORKSPACE" -s read-only --no-subagents -m "$MODEL" --effort "$EFFORT" "${IMG_ARGS[@]}" -o "$PRIVATE_REPORT" - < "$STDIN_FILE" > "$RUN_LOG" 2>&1 || { cat "$RUN_LOG" >&2; exit 1; }
  else
    "$CODEX_BIN" exec --skip-git-repo-check -C "$WORKSPACE" -s read-only --no-subagents -m "$MODEL" --effort "$EFFORT" -o "$PRIVATE_REPORT" - < "$STDIN_FILE" > "$RUN_LOG" 2>&1 || { cat "$RUN_LOG" >&2; exit 1; }
  fi
fi

# P1-07 (R5), R6-P1-10 & R7-P1-10: Verify private report artifact with --stdin-file so echoed source cannot trigger false INVALID!
VERIFY_RC=0
if [[ ${#VERIFY_SHOT_ARGS[@]} -gt 0 ]]; then
  "$PYTHON_BIN" "$SCRIPT_DIR/verify_gate.py" --report "$PRIVATE_REPORT" --log-file "$RUN_LOG" --stdin-file "$STDIN_FILE" --mode "$MODE" --print-report "${VERIFY_SHOT_ARGS[@]}" || VERIFY_RC=$?
else
  "$PYTHON_BIN" "$SCRIPT_DIR/verify_gate.py" --report "$PRIVATE_REPORT" --log-file "$RUN_LOG" --stdin-file "$STDIN_FILE" --mode "$MODE" --print-report || VERIFY_RC=$?
fi

if [[ -f "$PRIVATE_REPORT" ]]; then
  mkdir -p "$(dirname "$OUT_REPORT")"
  cp "$PRIVATE_REPORT" "$OUT_REPORT"
fi
exit "$VERIFY_RC"
