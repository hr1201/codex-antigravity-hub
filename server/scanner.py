from __future__ import annotations

import re
from pathlib import Path
from typing import Any

DEFAULT_SKIP_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "dist",
        "build",
        ".hub-runs",
        "data",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".next",
        ".nuxt",
        "coverage",
    }
)

BINARY_SUFFIXES = frozenset(
    {
        ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".bmp", ".svgz",
        ".mp4", ".webm", ".mov", ".mkv", ".mp3", ".wav", ".ogg", ".flac",
        ".pdf", ".zip", ".tar", ".gz", ".7z", ".rar", ".whl", ".pyc", ".pyd",
        ".exe", ".dll", ".so", ".dylib", ".woff", ".woff2", ".ttf", ".eot",
        ".sqlite", ".sqlite3", ".db", ".bin",
    }
)

BUILTIN_SECRET_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z_-]{20,}")),
    ("openai_api_key", re.compile(r"\bsk-(?:proj-)?[0-9A-Za-z_-]{20,}\b")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,})\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key_pem", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("feishu_webhook", re.compile(r"open\.feishu\.cn/open-apis/bot/v2/hook/[0-9A-Za-z-]+", re.I)),
    ("slack_webhook", re.compile(r"hooks\.slack\.com/services/T[0-9A-Z]+/B[0-9A-Z]+/[0-9A-Za-z]+")),
    ("bearer_literal", re.compile(r"Bearer\s+[0-9A-Za-z._-]{24,}")),
]

MAX_SCAN_FILE_BYTES = 2 * 1024 * 1024


def _should_skip_rel(rel: Path, skip_dirs: frozenset[str]) -> bool:
    for part in rel.parts[:-1]:
        if part in skip_dirs or part.endswith(".egg-info"):
            return True
    if len(rel.parts) >= 2 and rel.parts[0] == "docs" and rel.parts[1] == "superpowers":
        return True
    return False


def scan_workspace(
    workspace: Path,
    custom_patterns: list[str] | None = None,
    *,
    extra_skip_dirs: list[str] | None = None,
) -> dict[str, Any]:
    """Scan a workspace for leaked credentials/PII without ever returning raw secret values."""
    root = Path(workspace).resolve()
    if not root.is_dir():
        raise ValueError(f"Workspace directory does not exist: {workspace}")

    rules: list[tuple[str, re.Pattern[str]]] = list(BUILTIN_SECRET_RULES)
    for idx, pat in enumerate(custom_patterns or [], 1):
        raw = str(pat or "").strip()
        if not raw:
            continue
        try:
            rules.append((f"custom_{idx}", re.compile(raw)))
        except re.error as exc:
            raise ValueError(f"Invalid custom regex #{idx}: {exc}") from exc

    skip_dirs = (
        DEFAULT_SKIP_DIRS
        | frozenset({".ssh", ".aws", ".gnupg", ".kube"})
        | frozenset(str(d).strip() for d in (extra_skip_dirs or []) if str(d).strip())
    )
    scanned = 0
    hits: list[dict[str, Any]] = []

    import os

    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        cur_dir = Path(dirpath)
        rel_dir = cur_dir.relative_to(root)
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in skip_dirs
            and not d.endswith(".egg-info")
            and not (rel_dir.parts == ("docs",) and d == "superpowers")
        )
        for fname in sorted(filenames):
            path = cur_dir / fname
            try:
                resolved = path.resolve()
                resolved.relative_to(root)
            except (OSError, ValueError):
                continue
            if not resolved.is_file():
                continue
            rel = path.relative_to(root)
            if _should_skip_rel(rel, skip_dirs):
                continue
            if path.suffix.lower() in BINARY_SUFFIXES:
                continue
            try:
                if resolved.stat().st_size > MAX_SCAN_FILE_BYTES:
                    continue
                raw_bytes = resolved.read_bytes()
            except OSError:
                continue
            if b"\x00" in raw_bytes[:4096]:
                continue

            scanned += 1
            text = raw_bytes.decode("utf-8", errors="ignore")
            rel_posix = rel.as_posix()
            for line_no, line in enumerate(text.splitlines(), 1):
                for rule_name, rx in rules:
                    if rx.search(line):
                        hits.append({"rule": rule_name, "file": rel_posix, "line": line_no})
                        if len(hits) >= 200:
                            return {
                                "scanned_files": scanned,
                                "hit_count": len(hits),
                                "truncated": True,
                                "hits": hits,
                            }

    return {
        "scanned_files": scanned,
        "hit_count": len(hits),
        "truncated": False,
        "hits": hits,
    }
