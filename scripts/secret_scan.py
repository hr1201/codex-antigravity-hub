#!/usr/bin/env python3
"""Zero-dependency public secret & PII leak scanner for pre-commit / pre-publish checks."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.scanner import scan_workspace  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan a workspace for leaked keys, tokens, webhooks, or custom patterns.")
    parser.add_argument("workspace", nargs="?", default=".", help="Workspace directory to scan")
    parser.add_argument("--pattern", action="append", default=[], help="Extra regex pattern (repeatable)")
    args = parser.parse_args(argv)

    res = scan_workspace(Path(args.workspace), custom_patterns=args.pattern)
    print(f"SCANNED={res['scanned_files']} HITS={res['hit_count']} COMPLETE={res['complete']} UNREADABLE={res['unreadable_count']}")
    for hit in res["hits"]:
        print(f"LEAK [{hit['rule']}]: {hit['file']}:{hit['line']}")
    if not res["complete"]:
        for bad in res["unreadable_paths"]:
            print(f"UNREADABLE: {bad}", file=sys.stderr)
        print("ERROR: Secret scan was incomplete; fix permissions/errors and re-run.", file=sys.stderr)
    if res["hit_count"] > 0:
        return 1
    if not res["complete"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
