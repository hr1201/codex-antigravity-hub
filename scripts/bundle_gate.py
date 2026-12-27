#!/usr/bin/env python3
"""Bundle project source files into a single UTF-8 file for read-only Codex Final Gate stdin piping."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.runner import DEFAULT_MAX_BUNDLE_BYTES, build_source_bundle  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bundle source files for read-only Codex Final Gate review.")
    parser.add_argument("--workspace", default=".", help="Workspace directory (default: current dir)")
    parser.add_argument("--out", required=True, help="Output bundle text file path")
    parser.add_argument(
        "--include",
        default="server/**/*.py,web/src/**/*.ts,web/src/**/*.tsx,web/src/**/*.mjs,scripts/**,.github/workflows/*.yml,README*.md",
        help="Comma-separated include globs",
    )
    parser.add_argument("--exclude", default="", help="Extra comma-separated directory names to skip")
    parser.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BUNDLE_BYTES, help="Max bundle bytes (fail-closed)")
    parser.add_argument("--header", default="", help="Optional review instruction header prepended to bundle")
    parser.add_argument("--header-file", default="", help="Optional UTF-8 file containing review header (avoids shell quoting)")
    parser.add_argument("--git-ref", default="", help="Optional pinned Git commit SHA/ref to verify exact release manifest and content identity")
    args = parser.parse_args(argv)

    globs = [g.strip() for g in args.include.split(",") if g.strip()]
    excludes = [e.strip() for e in args.exclude.split(",") if e.strip()]
    try:
        res = build_source_bundle(
            Path(args.workspace),
            include_globs=globs,
            exclude_dirs=excludes,
            max_bytes=args.max_bytes,
            verify_git_ref=(args.git_ref.strip() or None),
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if res["unreadable_files"]:
        print(
            f"ERROR: Could not read matched files/directories: {', '.join(res['unreadable_files'][:10])}",
            file=sys.stderr,
        )
        return 3
    if res["truncated"]:
        print(
            f"ERROR: Bundle exceeded --max-bytes ({args.max_bytes}); narrow --include globs to prevent false PASS.",
            file=sys.stderr,
        )
        return 2
    if res["file_count"] == 0:
        print("ERROR: Source bundle matched 0 readable files; check --include globs.", file=sys.stderr)
        return 4

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    header_raw = Path(args.header_file).read_text(encoding="utf-8") if args.header_file else args.header
    header_block = (header_raw.strip() + "\n") if header_raw.strip() else ""
    # P1-04: Write exact UTF-8 LF bytes without Windows CRLF expansion!
    out_path.write_bytes((header_block + res["content"]).encode("utf-8"))
    print(f"Bundled {res['file_count']} files ({res['total_bytes']} bytes) -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
