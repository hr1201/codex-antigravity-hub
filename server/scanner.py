from __future__ import annotations

import codecs
import hashlib
import os
import re
import subprocess
import unicodedata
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
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".next",
        ".nuxt",
        "coverage",
    }
)

SENSITIVE_CREDENTIAL_DIRS = frozenset({".ssh", ".aws", ".gnupg", ".kube"})
SENSITIVE_SECRET_DIRS = frozenset({"secrets"})
MANDATORY_SENSITIVE_DIRS = SENSITIVE_CREDENTIAL_DIRS | SENSITIVE_SECRET_DIRS
SAFE_ENV_TEMPLATE_NAMES = frozenset({".env.example", ".env.sample", ".env.template"})
SENSITIVE_FILE_NAMES = frozenset(
    {
        ".env",
        "secrets.json",
        "secrets.yaml",
        "secrets.yml",
        "credentials.json",
        ".npmrc",
        ".pypirc",
        ".netrc",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "id_dsa",
    }
)
SENSITIVE_TRACKED_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".ovpn", ".log"})

BINARY_SUFFIXES = frozenset(
    {
        ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".bmp", ".svgz",
        ".mp4", ".webm", ".mov", ".mkv", ".mp3", ".wav", ".ogg", ".flac",
        ".pdf", ".zip", ".tar", ".gz", ".7z", ".rar", ".whl", ".pyc", ".pyd",
        ".exe", ".dll", ".so", ".dylib", ".woff", ".woff2", ".ttf", ".eot",
        ".sqlite", ".sqlite3", ".db", ".bin",
    }
)

TEXT_UTF16_HINT_SUFFIXES = frozenset(
    {
        ".ps1", ".psm1", ".psd1", ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
        ".json", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf", ".md", ".txt",
        ".sh", ".bash", ".zsh", ".bat", ".cmd", ".xml", ".html", ".htm", ".css", ".sql",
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

# P1-09: Whole-line regex matching up to 8M characters; lines beyond this cap still chunk-scan AND explicitly mark incomplete!
MAX_SCAN_LINE_CHARS = 8 * 1024 * 1024
STREAM_READ_CHARS = 256 * 1024
STREAM_OVERLAP_CHARS = 2048


def find_sensitive_ancestor(path: Path) -> str | None:
    """R6-P1-01: Return the first mandatory sensitive directory component (case-insensitive) in the resolved path or any ancestor."""
    resolved = Path(path).resolve()
    for part in resolved.parts:
        low = part.lower()
        if low in MANDATORY_SENSITIVE_DIRS:
            return part
    return None


def _looks_like_decoded_text(sample_text: str) -> bool:
    if not sample_text or "\x00" in sample_text:
        return False
    good = 0
    for ch in sample_text:
        if ch in ("\n", "\r", "\t"):
            good += 1
            continue
        cat = unicodedata.category(ch)
        if cat in ("Cn", "Co", "Cs", "Cc"):
            return False
        cp = ord(ch)
        if (0x20 <= cp <= 0x7E) or (0xA0 <= cp <= 0xD7FF) or (0xE000 <= cp <= 0xFFFD) or (0x10000 <= cp <= 0x10FFFF):
            good += 1
    return (good / len(sample_text)) >= 0.90


def plausible_utf16_decodings(raw: bytes) -> list[tuple[str, str]]:
    """R6-P1-03: Evaluate BOTH utf-16-le and utf-16-be strictly on full bytes without trusting parity heuristics."""
    if not raw or (len(raw) % 2) != 0:
        return []
    found: list[tuple[str, str]] = []
    for cand in ("utf-16-le", "utf-16-be"):
        try:
            decoded = raw.decode(cand, errors="strict")
        except UnicodeDecodeError:
            continue
        if _looks_like_decoded_text(decoded):
            found.append((cand, decoded))
    return found


BINARY_MAGIC_PREFIXES = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
    b"%PDF-",
    b"PK\x03\x04",
    b"\x1f\x8b",
    b"\x7fELF",
    b"SQLite format 3\x00",
    b"\x00asm",
    b"\xfe\xed\xfa\xce",
    b"\xcf\xfa\xed\xfe",
    b"\xce\xfa\xed\xfe",
    b"\xfe\xed\xfa\xcf",
)


def _has_binary_magic(data: bytes) -> bool:
    if data.startswith(BINARY_MAGIC_PREFIXES):
        return True
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] in (b"WEBP", b"WAVE", b"AVI "):
        return True
    return False


_PRINTABLE_ASCII_RUN_RE = re.compile(rb"[\x09\x0a\x0d\x20-\x7e]{8,}")
_CTRL_SPLIT_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+")


def _has_plausible_utf8_with_nul(raw: bytes) -> bool:
    """R7-P1-02, R8-P1-01/08 & R9-P1-07: Detect when NUL-bearing bytes also have a plausible ASCII/UTF-8 text
    interpretation (even when control chars like \\x0c are present, e.g. `x='AIza...'\x0c\x00` or
    `ERROR: Failed to load image: foo.png\\n\\x00`), without false-flagging genuine short/long CJK BOM-less UTF-16LE/BE files
    such as `# 你好\\nx=1\\n`!
    """
    if _PRINTABLE_ASCII_RUN_RE.search(raw):
        return True
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return False
    # R9-P1-07: If raw bytes are clearly single-parity BOM-less UTF-16LE/BE (even length, NULs exclusively on one
    # parity covering >50% of 2-byte code units, unique plausible UTF-16 decoding, and NO >=8-byte ASCII run),
    # do NOT false-flag short adjacent CJK codepoints like `你好` (`60 4F 7D 59`) as UTF-8-with-NUL!
    if len(raw) >= 4 and (len(raw) % 2) == 0:
        nul_even = sum(1 for i in range(0, len(raw), 2) if raw[i] == 0)
        nul_odd = sum(1 for i in range(1, len(raw), 2) if raw[i] == 0)
        if (nul_even == 0) != (nul_odd == 0):
            single_nuls = max(nul_even, nul_odd)
            code_units = len(raw) // 2
            if single_nuls >= 2 and (single_nuls / code_units) > 0.5 and len(plausible_utf16_decodings(raw)) == 1:
                # Still reject if any non-NUL UTF-8 segment contains genuine multi-byte UTF-8 (>= 0x80)
                if not any(ord(ch) >= 0x80 for ch in text):
                    return False
    for seg in _CTRL_SPLIT_RE.split(text):
        if len(seg) >= 4 and _looks_like_decoded_text(seg):
            return True
    return False


def read_text_strict(raw: bytes, label: str = "file", *, allow_bomless_utf16: bool = True) -> str:
    """R6-P1-09, R7-P1-11 & R8-P1-08: Shared strict BOM-aware + ambiguity-rejecting text decoder
    used by both server/runner.py and scripts/verify_gate.py so NUL-bearing logs/reports can NEVER
    be silently reinterpreted as UTF-16LE/BE or corrupted via errors='replace'!
    """
    if not raw:
        return ""
    if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        text = raw.decode("utf-32", errors="strict")
        if "\x00" in text:
            raise ValueError(f"Unexpected NUL character in UTF-32 {label}")
        return text
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", errors="strict")
        if "\x00" in text:
            raise ValueError(f"Unexpected NUL character in UTF-16 {label}")
        return text
    if raw.startswith(b"\xef\xbb\xbf"):
        text = raw.decode("utf-8-sig", errors="strict")
        if "\x00" in text:
            raise ValueError(f"Unexpected NUL character in UTF-8-BOM {label}")
        return text
    if b"\x00" not in raw:
        return raw.decode("utf-8", errors="strict")
    if _has_plausible_utf8_with_nul(raw):
        raise ValueError(f"Ambiguous NUL-bearing ASCII/UTF-8 text in {label}")
    if allow_bomless_utf16:
        plausible = plausible_utf16_decodings(raw)
        if len(plausible) == 1:
            return plausible[0][1]
    raise ValueError(f"Ambiguous or undecodable NUL-bearing text in {label}")


class _ConflictingUtf16BomDetector:
    """R11-P1-08 & R12-P1-05: Streaming-safe incremental detector for UTF-16 BOM (`FF FE` / `FE FF`)
    prepended to ASCII/UTF-8 text without NUL bytes. Produces identical decisions across whole-file
    detection (`detect_text_encoding`) and arbitrary chunk boundaries (`_scan_text_file_stream`).
    """

    def __init__(self) -> None:
        self._dec = codecs.getincrementaldecoder("utf-8")(errors="strict")
        self._total_bytes = 0
        self._saw_nul = False
        self._utf8_valid = True
        self._all_printable_ascii = True
        self._ascii_run = 0
        self._saw_ascii_run_8 = False
        self._utf8_total_chars = 0
        self._utf8_good_chars = 0
        self._utf8_bad_cat = False

    def _account_decoded(self, text: str) -> None:
        if not text:
            return
        if "\x00" in text:
            self._saw_nul = True
            self._utf8_bad_cat = True
            return
        for ch in text:
            self._utf8_total_chars += 1
            if ch in ("\n", "\r", "\t"):
                self._utf8_good_chars += 1
                continue
            cat = unicodedata.category(ch)
            if cat in ("Cn", "Co", "Cs", "Cc"):
                self._utf8_bad_cat = True
                continue
            cp = ord(ch)
            if (0x20 <= cp <= 0x7E) or (0xA0 <= cp <= 0xD7FF) or (0xE000 <= cp <= 0xFFFD) or (0x10000 <= cp <= 0x10FFFF):
                self._utf8_good_chars += 1

    def feed(self, chunk: bytes) -> None:
        if not chunk:
            return
        self._total_bytes += len(chunk)
        # R14-P1-02: NEVER early-return on NUL bytes! Always scan every byte across chunks so a legitimate
        # UTF-16 header containing NULs followed by an ASCII/UTF-8 credential run is always caught!
        for b in chunk:
            if b == 0:
                self._saw_nul = True
                self._all_printable_ascii = False
                self._ascii_run = 0
            elif b in (9, 10, 13) or (32 <= b <= 126):
                self._ascii_run += 1
                if self._ascii_run >= 8:
                    self._saw_ascii_run_8 = True
            else:
                self._all_printable_ascii = False
                self._ascii_run = 0
        if self._utf8_valid and not self._saw_nul:
            try:
                decoded = self._dec.decode(chunk, final=False)
                self._account_decoded(decoded)
            except UnicodeDecodeError:
                self._utf8_valid = False

    def finalize(self) -> bool:
        if self._total_bytes == 0:
            return False
        if (self._total_bytes % 2) != 0:
            return True
        # R13-P1-03 & R14-P1-02: Any >=8-byte printable ASCII run after a UTF-16 BOM — whether NUL-free
        # (including form-feed 0x0C) OR following a NUL-bearing UTF-16 header (mixed-encoding payload) —
        # is ambiguous and must trigger multi-view fallback scanning + complete=False!
        if self._saw_ascii_run_8:
            return True
        if self._saw_nul:
            return False
        if self._utf8_valid:
            try:
                tail = self._dec.decode(b"", final=True)
                self._account_decoded(tail)
            except UnicodeDecodeError:
                self._utf8_valid = False
        if not self._utf8_valid:
            return False
        if self._total_bytes >= 4 and self._all_printable_ascii:
            return True
        return False


def _has_conflicting_utf16_bom(data: bytes) -> bool:
    """R11-P1-08 & R12-P1-05: Detect UTF-16 BOM (`FF FE` / `FE FF`) prepended to ASCII/UTF-8 text without NUL bytes."""
    if len(data) < 2 or data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return False
    if not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return False
    det = _ConflictingUtf16BomDetector()
    det.feed(data[2:])
    return det.finalize()


def _stream_has_conflicting_utf16_bom(resolved: Path) -> bool:
    """R12-P1-05: Stream full file payload past the 2-byte UTF-16 BOM through the exact same incremental
    detector as _has_conflicting_utf16_bom(), eliminating 4096-byte multibyte UTF-8 split false negatives!
    """
    with resolved.open("rb") as fh:
        bom = fh.read(4)
        if len(bom) < 2 or bom.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
            return False
        if not bom.startswith((b"\xff\xfe", b"\xfe\xff")):
            return False
        det = _ConflictingUtf16BomDetector()
        if len(bom) > 2:
            det.feed(bom[2:])
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            det.feed(chunk)
        return det.finalize()


def decode_raw_cli_log_bytes(raw: bytes, label: str = "cli.log") -> str:
    """R10-P1-04 & R11-P1-04: Explicit strict UTF-8 (with optional complete 3-byte UTF-8 BOM) decoding contract for raw CLI execution capture.
    NEVER silently reinterprets leading FF FE / FE FF or NUL bytes as UTF-16, and rejects truncated EF / EF BB prefixes identically to RunManager.
    """
    if not raw:
        return ""
    if b"\x00" in raw:
        raise ValueError(f"Captured raw CLI output {label} contained unexpected NUL bytes.")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="strict")
    return raw.decode("utf-8", errors="strict")


def detect_text_encoding(data: bytes, suffix: str = "") -> str | None:
    """P1-08, P1-03 (R5), R6-P1-03, R7-P1-02/03 & R11-P1-08: Uniformly detect Unicode BOMs, unambiguous BOM-less UTF-16LE/BE,
    conflicting UTF-16 BOM + ASCII/UTF-8 payloads, and conflicting ASCII/UTF-8-with-NUL interpretations across ALL eligible non-binary files.

    Returns a Python codec name, '__ambiguous__' for unresolved/conflicting encodings,
    or None ONLY for confirmed binary files (BINARY_SUFFIXES or known binary magic headers).
    """
    if not data:
        return "utf-8"
    if suffix.lower() in BINARY_SUFFIXES or _has_binary_magic(data):
        return None
    if data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return "utf-32"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        if _has_conflicting_utf16_bom(data):
            return "__ambiguous__"
        return "utf-16"
    if data.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if b"\x00" not in data:
        return "utf-8"
    # R7-P1-02 & R7-P1-03: Preserve uncertainty whenever UTF-8-with-NUL conflicts with UTF-16 or multiple/zero UTF-16 decodings fit!
    if _has_plausible_utf8_with_nul(data):
        return "__ambiguous__"
    plausible = plausible_utf16_decodings(data)
    if len(plausible) == 1:
        return plausible[0][0]
    return "__ambiguous__"


def is_sensitive_path(rel: Path) -> bool:
    """P1-10 & P1-01 (R5): Shared case-insensitive sensitive directory/file policy across scanner and bundler."""
    for part in rel.parts[:-1]:
        if part.lower() in MANDATORY_SENSITIVE_DIRS:
            return True
    low = rel.name.lower()
    if low in SAFE_ENV_TEMPLATE_NAMES:
        return False
    if low in SENSITIVE_FILE_NAMES or low.startswith(".env"):
        return True
    if low == "secrets" or low.startswith(("secrets.", "secret.", "credentials.")):
        return True
    if low.startswith(("id_rsa", "id_ed25519", "id_ecdsa", "id_dsa")):
        return True
    if rel.suffix.lower() in SENSITIVE_TRACKED_SUFFIXES:
        return True
    return False


def _is_sensitive_tracked_rel(rel: Path) -> bool:
    return is_sensitive_path(rel)


def _scan_decoded_text(
    text: str,
    rel_posix: str,
    rules: list[tuple[str, re.Pattern[str]]],
    hits: list[dict[str, Any]],
    unreadable_paths: list[str],
    *,
    max_hits: int = 200,
) -> tuple[bool, bool]:
    line_no = 1
    exceeded_line_cap = False
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    for line_txt in norm.split("\n"):
        if len(line_txt) > MAX_SCAN_LINE_CHARS:
            exceeded_line_cap = True
        for rule_name, rx in rules:
            if rx.search(line_txt):
                hits.append({"rule": rule_name, "file": rel_posix, "line": line_no})
                if len(hits) >= max_hits:
                    if exceeded_line_cap:
                        unreadable_paths.append(f"{rel_posix} (line exceeded {MAX_SCAN_LINE_CHARS} chars)")
                    return True, True
        line_no += 1
    if exceeded_line_cap:
        unreadable_paths.append(f"{rel_posix} (line exceeded {MAX_SCAN_LINE_CHARS} chars; full-line regex context truncated)")
    return True, False


def _scan_bytes_blob(
    raw: bytes,
    rel_posix: str,
    suffix: str,
    rules: list[tuple[str, re.Pattern[str]]],
    hits: list[dict[str, Any]],
    unreadable_paths: list[str],
    *,
    max_hits: int = 200,
) -> tuple[bool, bool]:
    enc = detect_text_encoding(raw, suffix)
    if enc is None:
        return False, False
    if enc == "__ambiguous__":
        unreadable_paths.append(f"{rel_posix} (ambiguous encoding / NUL bytes in source file)")
        # R6-P1-03, R7-P1-02 & R8-P1-01: Scan ALL plausible AND lossy fallback views (UTF-16LE/BE + UTF-8 + NUL-stripped)
        # so control characters or NUL corruption can NEVER hide secrets!
        scanned_texts: list[str] = [cand_text for _cand_name, cand_text in plausible_utf16_decodings(raw)]
        for extra_enc in ("utf-16-le", "utf-16-be"):
            try:
                even_raw = raw[: len(raw) - (len(raw) % 2)]
                if even_raw:
                    dec = even_raw.decode(extra_enc, errors="ignore")
                    if dec and dec not in scanned_texts:
                        scanned_texts.append(dec)
            except Exception:
                pass
        utf8_raw = raw.decode("utf-8", errors="replace")
        if utf8_raw not in scanned_texts:
            scanned_texts.append(utf8_raw)
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")) and len(raw) > 2:
            after_bom_utf8 = raw[2:].decode("utf-8", errors="replace")
            if after_bom_utf8 and after_bom_utf8 not in scanned_texts:
                scanned_texts.append(after_bom_utf8)
        utf8_no_nul = utf8_raw.replace("\x00", "")
        if utf8_no_nul and utf8_no_nul not in scanned_texts:
            scanned_texts.append(utf8_no_nul)
        for cand_text in scanned_texts:
            _, hit_c = _scan_decoded_text(cand_text, rel_posix, rules, hits, unreadable_paths, max_hits=max_hits)
            if hit_c:
                return False, True
        return False, False
    try:
        text = raw.decode(enc, errors="strict")
    except UnicodeError:
        unreadable_paths.append(f"{rel_posix} (invalid {enc} encoding)")
        return False, False
    if "\x00" in text:
        unreadable_paths.append(f"{rel_posix} (unexpected NUL character in decoded {enc} text)")
        return False, False
    return _scan_decoded_text(text, rel_posix, rules, hits, unreadable_paths, max_hits=max_hits)


def _scan_text_file_stream(
    resolved: Path,
    rel_posix: str,
    rules: list[tuple[str, re.Pattern[str]]],
    hits: list[dict[str, Any]],
    unreadable_paths: list[str],
    *,
    max_hits: int = 200,
) -> tuple[bool, bool]:
    """P1-07, P1-08, P1-09 & P1-03 (R5): Detect Unicode encodings strictly, match whole lines up to MAX_SCAN_LINE_CHARS,
    and explicitly flag incomplete coverage if any line exceeds MAX_SCAN_LINE_CHARS or fails strict Unicode decoding.
    """
    with resolved.open("rb") as bin_fh:
        head = bin_fh.read(4096)

    has_bom = False
    if resolved.suffix.lower() in BINARY_SUFFIXES or _has_binary_magic(head):
        return False, False
    if head.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        enc = "utf-32"
        has_bom = True
    elif head.startswith((b"\xff\xfe", b"\xfe\xff")):
        if _stream_has_conflicting_utf16_bom(resolved):
            if resolved.stat().st_size <= MAX_SCAN_LINE_CHARS:
                return _scan_bytes_blob(
                    resolved.read_bytes(),
                    rel_posix,
                    resolved.suffix,
                    rules,
                    hits,
                    unreadable_paths,
                    max_hits=max_hits,
                )
            unreadable_paths.append(f"{rel_posix} (ambiguous UTF-16 BOM with plausible ASCII/UTF-8 payload)")
            # R14-P1-02: For huge (>8 MiB) mixed-encoding files, stream-scan BOTH the post-BOM UTF-8 view AND the
            # UTF-16 view so secrets in either the UTF-16 header or the ASCII/UTF-8 region are detected!
            for fb_enc, start_off in (("utf-8", 2), ("utf-16", 0)):
                try:
                    with resolved.open("rb") as raw_fh:
                        if start_off:
                            raw_fh.seek(start_off)
                        fb_dec = codecs.getincrementaldecoder(fb_enc)(errors="replace")
                        fb_carry = ""
                        fb_line = 1
                        while True:
                            raw_c = raw_fh.read(65536)
                            if not raw_c:
                                tail_s = fb_dec.decode(b"", final=True)
                                rem_s = (fb_carry + tail_s).replace("\r\n", "\n").replace("\r", "\n")
                                for ln_s in rem_s.split("\n"):
                                    for rule_name, rx in rules:
                                        if rx.search(ln_s):
                                            hits.append({"rule": rule_name, "file": rel_posix, "line": fb_line})
                                            if len(hits) >= max_hits:
                                                return False, True
                                    fb_line += 1
                                break
                            piece_s = fb_dec.decode(raw_c, final=False).replace("\r\n", "\n").replace("\r", "\n")
                            parts_s = (fb_carry + piece_s).split("\n")
                            fb_carry = parts_s.pop()
                            for ln_s in parts_s:
                                for rule_name, rx in rules:
                                    if rx.search(ln_s):
                                        hits.append({"rule": rule_name, "file": rel_posix, "line": fb_line})
                                        if len(hits) >= max_hits:
                                            return False, True
                                fb_line += 1
                            if len(fb_carry) > MAX_SCAN_LINE_CHARS:
                                for rule_name, rx in rules:
                                    if rx.search(fb_carry):
                                        hits.append({"rule": rule_name, "file": rel_posix, "line": fb_line})
                                        if len(hits) >= max_hits:
                                            return False, True
                                fb_carry = fb_carry[-STREAM_OVERLAP_CHARS:]
                except (OSError, UnicodeError):
                    pass
            return False, False
        enc = "utf-16"
        has_bom = True
    elif head.startswith(b"\xef\xbb\xbf"):
        enc = "utf-8-sig"
        has_bom = True
    elif b"\x00" in head:
        if resolved.stat().st_size > MAX_SCAN_LINE_CHARS:
            unreadable_paths.append(f"{rel_posix} (large BOM-less NUL-bearing file requires explicit BOM/UTF-8)")
            return False, False
        return _scan_bytes_blob(resolved.read_bytes(), rel_posix, resolved.suffix, rules, hits, unreadable_paths, max_hits=max_hits)
    else:
        enc = "utf-8"

    line_no = 1
    carry = ""
    exceeded_line_cap = False
    try:
        with resolved.open("r", encoding=enc, errors="strict", newline=None) as fh:
            while True:
                chunk = fh.read(STREAM_READ_CHARS)
                if not chunk:
                    if carry:
                        if len(carry) > MAX_SCAN_LINE_CHARS:
                            exceeded_line_cap = True
                        for rule_name, rx in rules:
                            if rx.search(carry):
                                hits.append({"rule": rule_name, "file": rel_posix, "line": line_no})
                                if len(hits) >= max_hits:
                                    if exceeded_line_cap:
                                        unreadable_paths.append(f"{rel_posix} (line exceeded {MAX_SCAN_LINE_CHARS} chars)")
                                    return True, True
                    break
                if "\x00" in chunk:
                    if not has_bom:
                        if resolved.stat().st_size <= MAX_SCAN_LINE_CHARS:
                            return _scan_bytes_blob(
                                resolved.read_bytes(),
                                rel_posix,
                                resolved.suffix,
                                rules,
                                hits,
                                unreadable_paths,
                                max_hits=max_hits,
                            )
                        unreadable_paths.append(f"{rel_posix} (unexpected NUL bytes after offset 4096)")
                        return False, False
                    unreadable_paths.append(f"{rel_posix} (unexpected NUL bytes in {enc} file)")
                    return False, False
                buf = carry + chunk
                parts = buf.split("\n")
                carry = parts.pop()
                for line_txt in parts:
                    if len(line_txt) > MAX_SCAN_LINE_CHARS:
                        exceeded_line_cap = True
                    for rule_name, rx in rules:
                        if rx.search(line_txt):
                            hits.append({"rule": rule_name, "file": rel_posix, "line": line_no})
                            if len(hits) >= max_hits:
                                if exceeded_line_cap:
                                    unreadable_paths.append(f"{rel_posix} (line exceeded {MAX_SCAN_LINE_CHARS} chars)")
                                return True, True
                    line_no += 1
                if len(carry) > MAX_SCAN_LINE_CHARS:
                    exceeded_line_cap = True
                    for rule_name, rx in rules:
                        if rx.search(carry):
                            hits.append({"rule": rule_name, "file": rel_posix, "line": line_no})
                            if len(hits) >= max_hits:
                                unreadable_paths.append(f"{rel_posix} (line exceeded {MAX_SCAN_LINE_CHARS} chars)")
                                return True, True
                    carry = carry[-STREAM_OVERLAP_CHARS:]
    except UnicodeError:
        # R6-P1-03 & R7-P1-02: A BOM-less UTF-16 file with >4096 leading non-ASCII bytes (e.g. CJK) has no NUL in head[:4096]
        # and fails strict UTF-8 decode on byte 0..4095 -> check full bytes for BOM-less UTF-16 before declaring invalid UTF-8!
        if not has_bom and enc == "utf-8" and resolved.stat().st_size <= MAX_SCAN_LINE_CHARS:
            raw_full = resolved.read_bytes()
            if b"\x00" in raw_full:
                return _scan_bytes_blob(
                    raw_full,
                    rel_posix,
                    resolved.suffix,
                    rules,
                    hits,
                    unreadable_paths,
                    max_hits=max_hits,
                )
        unreadable_paths.append(f"{rel_posix} (invalid {enc} encoding)")
        return False, False

    if exceeded_line_cap:
        unreadable_paths.append(f"{rel_posix} (line exceeded {MAX_SCAN_LINE_CHARS} chars; full-line regex context truncated)")
    return True, False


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
    """Scan a workspace for leaked credentials/PII and publishable sensitive paths without returning raw secrets."""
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

    skip_dirs = DEFAULT_SKIP_DIRS | frozenset(str(d).strip() for d in (extra_skip_dirs or []) if str(d).strip())
    scanned = 0
    scanned_rels: set[str] = set()
    hits: list[dict[str, Any]] = []
    unreadable_paths: list[str] = []
    tracked_rels: list[str] = []
    flagged_tracked_paths: set[str] = set()

    def _truncated_response() -> dict[str, Any]:
        return {
            "scanned_files": scanned,
            "hit_count": len(hits),
            "truncated": True,
            "complete": False,
            "unreadable_count": len(unreadable_paths),
            "unreadable_paths": unreadable_paths[:50],
            "hits": hits,
        }

    # R6-P1-01: Apply mandatory sensitive-directory policy to the resolved workspace root and ALL its ancestors!
    sens_ancestor = find_sensitive_ancestor(root)
    if sens_ancestor is not None:
        hits.append({"rule": "sensitive_workspace_root", "file": f". ({sens_ancestor})", "line": 1})

    # P1-10, P1-02 (R5), R6-P1-02 & R7-P1-04: Discover enclosing Git worktree (even for nested workspaces like repo/web!)
    # and inspect ALL index blobs scoped to `root` via `git ls-files --stage -z -- .` + `git cat-file --batch`!
    has_enclosing_git = any((p / ".git").exists() for p in (root, *root.parents))
    inside_git_worktree = False
    if has_enclosing_git:
        try:
            rp = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if rp.returncode == 0 and rp.stdout.strip().lower() == "true":
                inside_git_worktree = True
            else:
                # R8-P1-02: Whenever enclosing .git metadata exists (even for nested workspaces like repo/web!),
                # worktree discovery failure MUST mark complete=False so staged secrets are never silently skipped!
                unreadable_paths.append(".git (enclosing git worktree discovery failed)")
        except Exception:
            unreadable_paths.append(".git (git rev-parse unavailable)")

    if inside_git_worktree:
        staged_blobs_to_scan: list[tuple[str, str, str]] = []
        seen_tracked_rels: set[str] = set()
        try:
            gp = subprocess.run(
                ["git", "-C", str(root), "ls-files", "--stage", "-z", "--", "."],
                capture_output=True,
                timeout=20,
                check=False,
            )
            if gp.returncode == 0:
                for raw_entry in gp.stdout.split(b"\x00"):
                    if not raw_entry:
                        continue
                    tab_idx = raw_entry.find(b"\t")
                    if tab_idx <= 0:
                        unreadable_paths.append(".git (malformed git ls-files --stage entry)")
                        continue
                    meta_parts = raw_entry[:tab_idx].decode("ascii", errors="replace").split()
                    rel_str = raw_entry[tab_idx + 1 :].decode("utf-8", errors="replace")
                    if len(meta_parts) != 3:
                        unreadable_paths.append(f"{rel_str} (malformed index stage entry)")
                        continue
                    mode_str, obj_sha, stage_str = meta_parts
                    if rel_str not in seen_tracked_rels:
                        seen_tracked_rels.add(rel_str)
                        tracked_rels.append(rel_str)
                        if is_sensitive_path(Path(rel_str)):
                            flagged_tracked_paths.add(rel_str)
                            hits.append({"rule": "sensitive_tracked_path", "file": rel_str, "line": 1})
                            if len(hits) >= 200:
                                return _truncated_response()
                    if mode_str == "160000" or Path(rel_str).suffix.lower() in BINARY_SUFFIXES:
                        continue
                    matches_wt = False
                    if stage_str == "0":
                        wt_path = root / rel_str
                        try:
                            wt_resolved = wt_path.resolve()
                            wt_resolved.relative_to(root)
                            if wt_resolved.is_file() and not wt_path.is_symlink():
                                wt_bytes = wt_resolved.read_bytes()
                                wt_sha = hashlib.sha1(f"blob {len(wt_bytes)}\0".encode("ascii") + wt_bytes).hexdigest()
                                matches_wt = wt_sha == obj_sha
                        except Exception:
                            matches_wt = False
                    if not matches_wt:
                        staged_blobs_to_scan.append((obj_sha, stage_str, rel_str))
            else:
                unreadable_paths.append(".git (git ls-files --stage failed)")
        except Exception:
            unreadable_paths.append(".git (git ls-files --stage unavailable)")

        if staged_blobs_to_scan:
            try:
                batch_in = ("\n".join(sha for sha, _, _ in staged_blobs_to_scan) + "\n").encode("ascii")
                gc = subprocess.run(
                    ["git", "-C", str(root), "cat-file", "--batch"],
                    input=batch_in,
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
                if gc.returncode != 0:
                    unreadable_paths.append(".git (git cat-file --batch failed)")
                else:
                    buf = gc.stdout
                    pos = 0
                    for obj_sha, stage_str, rel_str in staged_blobs_to_scan:
                        nl = buf.find(b"\n", pos)
                        if nl == -1:
                            unreadable_paths.append(f"{rel_str} (truncated index blob stream)")
                            break
                        header_line = buf[pos:nl].decode("ascii", errors="replace").strip()
                        pos = nl + 1
                        h_parts = header_line.split()
                        if len(h_parts) == 2 and h_parts[1] == "missing":
                            unreadable_paths.append(f"{rel_str} (unresolved index object {obj_sha[:12]})")
                            continue
                        if len(h_parts) != 3 or not h_parts[2].isdigit():
                            unreadable_paths.append(f"{rel_str} (malformed index object header)")
                            break
                        obj_type = h_parts[1]
                        obj_size = int(h_parts[2])
                        if pos + obj_size > len(buf):
                            unreadable_paths.append(f"{rel_str} (truncated index blob payload)")
                            break
                        blob_bytes = buf[pos : pos + obj_size]
                        pos += obj_size
                        if pos < len(buf) and buf[pos : pos + 1] == b"\n":
                            pos += 1
                        if obj_type != "blob":
                            unreadable_paths.append(f"{rel_str} (unexpected index object type {obj_type})")
                            continue
                        label = f"{rel_str} (staged)" if stage_str == "0" else f"{rel_str} (stage {stage_str})"
                        _, hit_c = _scan_bytes_blob(
                            blob_bytes,
                            label,
                            Path(rel_str).suffix,
                            rules,
                            hits,
                            unreadable_paths,
                            max_hits=200,
                        )
                        if hit_c:
                            return _truncated_response()
            except Exception:
                unreadable_paths.append(".git (git cat-file --batch unavailable)")

        # R15-P1-04: Scan newly reachable outgoing commit history blobs relative to verified remote tip
        # (or all reachable history on first publication) so credentials deleted in a later commit cannot be pushed!
        try:
            head_chk = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "--verify", "--quiet", "HEAD^{commit}"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if head_chk.returncode == 0 and head_chk.stdout.strip():
                head_sha = head_chk.stdout.strip()
                remote_tip: str | None = None
                for cand_ref in ("refs/remotes/origin/main^{commit}", "@{u}^{commit}"):
                    rt = subprocess.run(
                        ["git", "-C", str(root), "rev-parse", "--verify", "--quiet", cand_ref],
                        capture_output=True,
                        text=True,
                        timeout=10,
                        check=False,
                    )
                    if rt.returncode == 0 and rt.stdout.strip():
                        cand_sha = rt.stdout.strip()
                        anc = subprocess.run(
                            ["git", "-C", str(root), "merge-base", "--is-ancestor", cand_sha, head_sha],
                            capture_output=True,
                            timeout=10,
                            check=False,
                        )
                        if anc.returncode == 0:
                            remote_tip = cand_sha
                            break
                rev_cmd = ["git", "-C", str(root), "rev-list", "--objects", head_sha]
                if remote_tip is not None:
                    rev_cmd.append(f"^{remote_tip}")
                rl = subprocess.run(rev_cmd, capture_output=True, timeout=30, check=False)
                if rl.returncode != 0:
                    unreadable_paths.append(".git (git rev-list outgoing history failed)")
                else:
                    outgoing_blobs: list[tuple[str, str]] = []
                    seen_out_shas: set[str] = {sha for sha, _, _ in staged_blobs_to_scan}
                    for raw_line in rl.stdout.splitlines():
                        sp_i = raw_line.find(b" ")
                        if sp_i <= 0:
                            continue
                        o_sha = raw_line[:sp_i].decode("ascii", errors="replace").strip()
                        o_path = raw_line[sp_i + 1 :].decode("utf-8", errors="replace").strip()
                        if not o_sha or not o_path:
                            continue
                        if is_sensitive_path(Path(o_path)):
                            if o_path not in flagged_tracked_paths:
                                flagged_tracked_paths.add(o_path)
                                hits.append({"rule": "sensitive_outgoing_path", "file": f"{o_path} (outgoing {o_sha[:12]})", "line": 1})
                                if len(hits) >= 200:
                                    return _truncated_response()
                        if o_sha in seen_out_shas or Path(o_path).suffix.lower() in BINARY_SUFFIXES:
                            continue
                        seen_out_shas.add(o_sha)
                        outgoing_blobs.append((o_sha, o_path))
                    if outgoing_blobs:
                        out_in = ("\n".join(s for s, _ in outgoing_blobs) + "\n").encode("ascii")
                        gc_out = subprocess.run(
                            ["git", "-C", str(root), "cat-file", "--batch"],
                            input=out_in,
                            capture_output=True,
                            timeout=60,
                            check=False,
                        )
                        if gc_out.returncode != 0:
                            unreadable_paths.append(".git (git cat-file --batch for outgoing commits failed)")
                        else:
                            obuf = gc_out.stdout
                            opos = 0
                            for o_sha, o_path in outgoing_blobs:
                                onl = obuf.find(b"\n", opos)
                                if onl == -1:
                                    unreadable_paths.append(f"{o_path} (truncated outgoing object stream)")
                                    break
                                ohdr = obuf[opos:onl].decode("ascii", errors="replace").strip()
                                opos = onl + 1
                                oparts = ohdr.split()
                                if len(oparts) == 2 and oparts[1] == "missing":
                                    unreadable_paths.append(f"{o_path} (missing outgoing object {o_sha[:12]})")
                                    continue
                                if len(oparts) != 3 or not oparts[2].isdigit():
                                    unreadable_paths.append(f"{o_path} (malformed outgoing object header)")
                                    break
                                otype = oparts[1]
                                osize = int(oparts[2])
                                if opos + osize > len(obuf):
                                    unreadable_paths.append(f"{o_path} (truncated outgoing blob payload)")
                                    break
                                obytes = obuf[opos : opos + osize]
                                opos += osize
                                if opos < len(obuf) and obuf[opos : opos + 1] == b"\n":
                                    opos += 1
                                if otype != "blob":
                                    continue
                                _, hit_o = _scan_bytes_blob(
                                    obytes,
                                    f"{o_path} (outgoing {o_sha[:12]})",
                                    Path(o_path).suffix,
                                    rules,
                                    hits,
                                    unreadable_paths,
                                    max_hits=200,
                                )
                                if hit_o:
                                    return _truncated_response()
        except Exception:
            unreadable_paths.append(".git (outgoing commit history scan unavailable)")

    def _on_walk_error(err: OSError) -> None:
        bad = getattr(err, "filename", None)
        if bad:
            try:
                rel_bad = Path(bad).resolve().relative_to(root).as_posix()
            except Exception:
                rel_bad = str(bad)
        else:
            rel_bad = str(err)
        unreadable_paths.append(rel_bad)

    for dirpath, dirnames, filenames in os.walk(root, topdown=True, onerror=_on_walk_error, followlinks=False):
        cur_dir = Path(dirpath)
        rel_dir = cur_dir.relative_to(root)
        next_dirs: list[str] = []
        for d in sorted(dirnames):
            # P1-10 & P1-01 (R5): NEVER silently skip credential/secret dirs (.ssh, .aws, .gnupg, .kube, secrets) — flag case-insensitively!
            if d.lower() in MANDATORY_SENSITIVE_DIRS:
                cred_rel = (rel_dir / d).as_posix() if rel_dir.parts else d
                hits.append({"rule": "sensitive_credential_dir", "file": cred_rel, "line": 1})
                if len(hits) >= 200:
                    return _truncated_response()
                continue
            if (
                d in skip_dirs
                or d.endswith(".egg-info")
                or (rel_dir.parts == ("docs",) and d == "superpowers")
            ):
                continue
            next_dirs.append(d)
        dirnames[:] = next_dirs

        for fname in sorted(filenames):
            path = cur_dir / fname
            rel = path.relative_to(root)
            if _should_skip_rel(rel, skip_dirs):
                continue
            if path.suffix.lower() in BINARY_SUFFIXES:
                continue
            try:
                resolved = path.resolve()
                resolved_rel = resolved.relative_to(root)
            except ValueError:
                continue
            except OSError:
                unreadable_paths.append(rel.as_posix())
                continue
            if _should_skip_rel(resolved_rel, skip_dirs) or resolved.suffix.lower() in BINARY_SUFFIXES:
                continue
            if not resolved.is_file():
                continue
            rel_posix = rel.as_posix()
            try:
                was_text, hit_cap = _scan_text_file_stream(
                    resolved,
                    rel_posix,
                    rules,
                    hits,
                    unreadable_paths,
                    max_hits=200,
                )
            except OSError:
                unreadable_paths.append(rel_posix)
                continue
            if not was_text:
                continue
            scanned += 1
            scanned_rels.add(rel_posix)
            if hit_cap:
                return _truncated_response()

    # P1-02 (R5): Scan tracked files that were skipped during directory traversal (e.g. web/public/build/config.js)!
    for rel_str in tracked_rels:
        if rel_str in scanned_rels:
            continue
        p_tracked = root / rel_str
        if p_tracked.suffix.lower() in BINARY_SUFFIXES:
            continue
        try:
            resolved_t = p_tracked.resolve()
            resolved_t.relative_to(root)
        except ValueError:
            continue
        except OSError:
            unreadable_paths.append(rel_str)
            continue
        if not resolved_t.is_file() or resolved_t.suffix.lower() in BINARY_SUFFIXES:
            continue
        try:
            was_text, hit_cap = _scan_text_file_stream(
                resolved_t,
                rel_str,
                rules,
                hits,
                unreadable_paths,
                max_hits=200,
            )
        except OSError:
            unreadable_paths.append(rel_str)
            continue
        if not was_text:
            continue
        scanned += 1
        scanned_rels.add(rel_str)
        if hit_cap:
            return _truncated_response()

    return {
        "scanned_files": scanned,
        "hit_count": len(hits),
        "truncated": False,
        "complete": len(unreadable_paths) == 0,
        "unreadable_count": len(unreadable_paths),
        "unreadable_paths": unreadable_paths[:50],
        "hits": hits,
    }
