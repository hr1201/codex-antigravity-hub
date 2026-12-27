#!/usr/bin/env python3
"""Shared authoritative Final Gate report & screenshot verifier for standalone PowerShell/Bash dispatchers."""
from __future__ import annotations

import argparse
import base64
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.runner import detect_cli_attachment_error, normalize_prompt_text, parse_gate_report, validate_screenshots  # noqa: E402
from server.scanner import decode_raw_cli_log_bytes, read_text_strict  # noqa: E402


def _read_text_strict(path: Path, *, allow_bomless_utf16: bool = True) -> str:
    """R6-P1-09, R7-P1-11 & R8-P1-08: Shared strict ambiguity-rejecting decoder."""
    return read_text_strict(path.read_bytes(), label=path.name, allow_bomless_utf16=allow_bomless_utf16)


def _ps_single_quote(value: str) -> str:
    """PowerShell 5.1 single-quoted literal escaping ASCII and Unicode single quotes."""
    out = value
    for q in ("'", "\u2018", "\u2019", "\u201a", "\u201b"):
        out = out.replace(q, q + q)
    return "'" + out + "'"


def _normalize_effective_prompt(text: str) -> str:
    """R7-P1-12 & R8-P1-09: Shared BOM (U+FEFF) + Unicode whitespace normalization."""
    return normalize_prompt_text(text)


def main(argv: list[str] | None = None) -> int:
    # R8-P1-05: Always emit UTF-8 on stdout/stderr regardless of Windows ANSI codepage!
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="strict")
            except Exception:
                pass

    parser = argparse.ArgumentParser(description="Validate visual attachments, prompts, and authoritative final_gate verdict.")
    parser.add_argument("--validate-images", action="store_true", help="Validate screenshot files before launch and print absolute paths")
    parser.add_argument("--exec-capture", action="store_true", help="Execute command after -- piping raw stdin-file and saving exact raw stdout+stderr bytes to --log-file")
    parser.add_argument("--out-file", default="", help="Optional UTF-8 output file path for --validate-images")
    parser.add_argument("--check-prompt", default="", help="Validate and normalize a prompt file (exit 0 if non-empty, 3 if empty/whitespace/BOM-only)")
    parser.add_argument("--workspace", default=".", help="Workspace directory")
    parser.add_argument("--report", default="", help="Path to generated report Markdown file")
    parser.add_argument("--log-file", default="", help="Explicitly required CLI stdout/stderr log file (strict raw UTF-8 / UTF-8-BOM contract)")
    parser.add_argument("--legacy-utf16-log", action="store_true", help="Explicitly opt into legacy UTF-16 log ingestion for --log-file")
    parser.add_argument("--stdin-file", default="", help="Optional stdin prompt/bundle file to distinguish echoed source from CLI diagnostics")
    parser.add_argument("--mode", default="final_gate", choices=["blind_review", "track_dev", "final_gate"])
    parser.add_argument("--screenshot", action="append", default=[], help="Screenshot path (repeatable)")
    parser.add_argument("--print-report", action="store_true", help="Print report content once to stdout")
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    exec_cmd: list[str] = []
    if "--" in raw_argv:
        sep_idx = raw_argv.index("--")
        exec_cmd = raw_argv[sep_idx + 1 :]
        raw_argv = raw_argv[:sep_idx]
    args = parser.parse_args(raw_argv)

    if args.exec_capture:
        # R9-P1-06: Preserve 100% exact raw OS bytes from Codex stdout+stderr (zero PowerShell string decoding/replacement!)
        if not exec_cmd or not args.stdin_file or not args.log_file:
            print("ERROR: --exec-capture requires --stdin-file, --log-file, and -- <command...>", file=sys.stderr)
            return 2
        in_path = Path(args.stdin_file)
        log_out_path = Path(args.log_file)
        if not in_path.is_file():
            print(f"ERROR: Stdin file not found: {args.stdin_file}", file=sys.stderr)
            return 2
        log_out_path.parent.mkdir(parents=True, exist_ok=True)
        # R10-P1-05: On Windows, execute .ps1 CLI shims (e.g. npm-generated codex.ps1) via trusted PowerShell
        # using -EncodedCommand + stop-parsing `--` so literal args like `-` and Unicode paths never fail PS parameter binding!
        launch_cmd = list(exec_cmd)
        if os.name == "nt" and launch_cmd and Path(launch_cmd[0]).suffix.lower() == ".ps1":
            ps_path = Path(launch_cmd[0]).expanduser()
            if not ps_path.is_file():
                print(f"ERROR: PowerShell CLI shim not found: {launch_cmd[0]}", file=sys.stderr)
                return 2
            ps_exe = (
                shutil.which("powershell.exe")
                or shutil.which("powershell")
                or r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
            )
            ps_args = " ".join(_ps_single_quote(a) for a in launch_cmd[1:])
            ps_invoke = (
                f"& {_ps_single_quote(str(ps_path.resolve()))} -- {ps_args}; exit $LASTEXITCODE"
                if ps_args
                else f"& {_ps_single_quote(str(ps_path.resolve()))}; exit $LASTEXITCODE"
            )
            encoded = base64.b64encode(ps_invoke.encode("utf-16-le")).decode("ascii")
            launch_cmd = [ps_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded]
        try:
            with in_path.open("rb") as f_in, log_out_path.open("wb") as f_log:
                proc = subprocess.run(launch_cmd, stdin=f_in, stdout=f_log, stderr=subprocess.STDOUT, check=False)
            return int(proc.returncode)
        except OSError as exc:
            print(f"ERROR: Failed to launch command: {exc}", file=sys.stderr)
            return 2

    if args.check_prompt:
        p_path = Path(args.check_prompt)
        if not p_path.is_file():
            print(f"ERROR: Prompt file not found: {args.check_prompt}", file=sys.stderr)
            return 2
        try:
            raw_prompt = _read_text_strict(p_path, allow_bomless_utf16=True)
        except (OSError, UnicodeError, ValueError) as exc:
            print(f"ERROR: Prompt file could not be decoded cleanly: {exc}", file=sys.stderr)
            return 2
        normalized = _normalize_effective_prompt(raw_prompt)
        if not normalized:
            return 3
        p_path.write_bytes((normalized + "\n").encode("utf-8"))
        return 0

    if args.validate_images:
        try:
            validated = validate_screenshots(args.screenshot, Path(args.workspace))
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        lines = [str(p) for p in validated]
        if args.out_file:
            Path(args.out_file).write_bytes(("\n".join(lines) + ("\n" if lines else "")).encode("utf-8"))
        else:
            for ln in lines:
                print(ln)
        return 0

    report_path = Path(args.report) if args.report else None
    if report_path is None or not report_path.is_file():
        print("ERROR: Expected report file was not created.", file=sys.stderr)
        return 2

    try:
        report_text = _read_text_strict(report_path, allow_bomless_utf16=True)
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"ERROR: Report file could not be decoded cleanly: {exc}", file=sys.stderr)
        return 2
    if not report_text.strip():
        print("ERROR: Generated report file is empty.", file=sys.stderr)
        return 2

    if args.print_report:
        sys.stdout.write(report_text)
        if not report_text.endswith("\n"):
            sys.stdout.write("\n")

    if args.mode != "final_gate":
        return 0

    # R7-P1-11: Reject missing, unreadable, or undecodable explicitly requested evidence logs!
    log_lines: list[str] = []
    if args.log_file:
        log_path = Path(args.log_file)
        if not log_path.is_file():
            print(f"ERROR: Explicitly requested CLI log file does not exist: {args.log_file}", file=sys.stderr)
            return 2
        try:
            if args.legacy_utf16_log:
                log_text = _read_text_strict(log_path, allow_bomless_utf16=True)
            else:
                # R10-P1-04: Explicit strict UTF-8 / UTF-8-BOM raw execution contract (identical to RunManager._drain_stdout)!
                log_text = decode_raw_cli_log_bytes(log_path.read_bytes(), label=log_path.name)
            log_lines = [log_text] if log_text else []
        except (OSError, UnicodeError, ValueError) as exc:
            print(f"ERROR: Could not decode CLI log file cleanly: {exc}", file=sys.stderr)
            return 2

    stdin_text = ""
    if args.stdin_file:
        sf_path = Path(args.stdin_file)
        if sf_path.is_file():
            try:
                stdin_text = _read_text_strict(sf_path, allow_bomless_utf16=True)
            except (OSError, UnicodeError, ValueError):
                stdin_text = ""

    has_attach_err = detect_cli_attachment_error(log_lines, stdin_text=stdin_text) if args.screenshot else False
    parsed = parse_gate_report(
        report_text,
        "final_gate",
        expected_screenshots=args.screenshot,
        has_attachment_error=has_attach_err,
    )
    verdict = parsed["verdict"]
    p0 = parsed["p0_count"]
    p1 = parsed["p1_count"]
    if verdict == "PASS" and p0 == 0 and p1 == 0:
        return 0
    if verdict == "FAIL":
        print(f"FINAL_GATE_FAILED: P0={p0} P1={p1}", file=sys.stderr)
        return 1
    print(f"FINAL_GATE_INVALID: report failed strict verdict/visual verification (verdict={verdict})", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
