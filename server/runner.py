from __future__ import annotations

import codecs
import ctypes
import glob
import hashlib
import json
import os
import queue
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zlib
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from server.scanner import (
    BINARY_SUFFIXES,
    DEFAULT_SKIP_DIRS,
    MANDATORY_SENSITIVE_DIRS,
    SAFE_ENV_TEMPLATE_NAMES,
    SENSITIVE_CREDENTIAL_DIRS,
    SENSITIVE_FILE_NAMES,
    SENSITIVE_TRACKED_SUFFIXES,
    detect_text_encoding,
    find_sensitive_ancestor,
    is_sensitive_path,
    read_text_strict,
)

if os.name == "nt":
    import msvcrt

_REAL_POPEN = subprocess.Popen
_WIN_SPAWN_LOCK = threading.Lock()

SENSITIVE_DIR_NAMES = MANDATORY_SENSITIVE_DIRS
SENSITIVE_POSIX_PREFIXES = ("/etc", "/system", "/private/etc", "/root")
SENSITIVE_WINDOWS_NAMES = frozenset({"windows", "system32", "program files", "program files (x86)"})
SAFE_ENV_TEMPLATES = SAFE_ENV_TEMPLATE_NAMES
SENSITIVE_FILE_SUFFIXES = SENSITIVE_TRACKED_SUFFIXES
# R8-P1-06: Restrict accepted screenshots strictly to formats with full bounded bitstream decoding (PNG & JPEG).
ALLOWED_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg"})
MAX_IMAGE_BYTES = 30 * 1024 * 1024
DEFAULT_MAX_BUNDLE_BYTES = 1_500_000
MAX_CONCURRENT_RUNS = 3
_POSIX_SUBREAPER_WAIT_SEC = 6.0
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_IMAGE_ATTACH_ERR_RE = re.compile(
    r"(?:failed to (?:load|read|open|decode|attach) (?:local )?image"
    r"|unable to (?:read|load|open|decode|attach) (?:local )?image"
    r"|could not (?:attach|load|read|open|decode) (?:local )?image"
    r"|cannot attach (?:local )?image"
    r"|image attachment (?:error|failed)"
    r"|error (?:reading|loading|decoding) (?:local )?image)",
    flags=re.IGNORECASE,
)
_STRUCTURED_CLI_PREFIX_RE = re.compile(
    r"^\s*(?:\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?\s+)?"
    r"(?:(?:\[(?:error|err|fatal|warn(?:ing)?)\]|(?:ERROR|FATAL|WARN(?:ING)?|stderr)\b)\s*[:\-]?\s*"
    r"|codex(?:_core)?\b[^\n]*?(?:\b(?:ERROR|WARN(?:ING)?|error|warn)\b|cannot attach\b)"
    r"|\{\"[^\"]+\":"
    r"|failed to (?:load|read|open|decode|attach) (?:local )?image"
    r"|unable to (?:read|load|open|decode|attach) (?:local )?image"
    r"|could not (?:attach|load|read|open|decode) (?:local )?image"
    r"|cannot attach (?:local )?image"
    r"|image attachment (?:error|failed)"
    r"|error (?:reading|loading|decoding) (?:local )?image)",
    flags=re.IGNORECASE,
)


def normalize_prompt_text(text: str) -> str:
    """R7-P1-12 & R8-P1-09: Single shared normalization stripping U+FEFF BOM and all Unicode whitespace."""
    return str(text or "").replace("\ufeff", "").strip()


def _host_supports_write_containment() -> bool:
    """R9-P1-01: Exclusive allow_write reservations require kernel-enforced process-tree containment
    (Windows Job Objects or Linux PR_SET_CHILD_SUBREAPER). Apple XNU rejects kqueue NOTE_TRACK with ENOTSUP.
    """
    return os.name == "nt" or sys.platform.lower().startswith("linux")


def _current_linux_boot_ticks() -> int | None:
    """Return conservative Linux kernel boot ticks (CLOCK_BOOTTIME * SC_CLK_TCK minus 1s safety margin)."""
    if not sys.platform.lower().startswith("linux"):
        return None
    try:
        clk_tck = int(os.sysconf("SC_CLK_TCK"))
        if clk_tck <= 0:
            return None
        if hasattr(time, "CLOCK_BOOTTIME"):
            uptime_sec = float(time.clock_gettime(time.CLOCK_BOOTTIME))
        else:
            uptime_sec = float(Path("/proc/uptime").read_text(encoding="ascii").split()[0])
        return max(0, int(uptime_sec * clk_tck) - clk_tck)
    except Exception:
        return None


def _build_posix_containment_argv(
    argv: list[str],
    *,
    posix_marker: str,
    confirm_file: Path | None = None,
    ready_fd: int | None = None,
    platform_name: str | None = None,
    has_kqueue_proc: bool | None = None,
) -> tuple[list[str], bool]:
    """R8-P0-01, R8-P1-03, R9-P0-01, R9-P1-01 & R10-P1-02: Build isolated `-I` absolute-path containment wrapper argv
    for Linux PR_SET_CHILD_SUBREAPER with positive cleanup confirmation file and ready handshake FD!
    """
    _ = has_kqueue_proc  # Retained for signature compatibility; macOS XNU returns ENOTSUP on NOTE_TRACK.
    plat = (platform_name if platform_name is not None else sys.platform).lower()
    if plat.startswith("linux"):
        script = str(Path(__file__).resolve().with_name("_posix_subreaper.py"))
        cmd = [sys.executable, "-I", script, "--marker", posix_marker]
        if confirm_file is not None:
            cmd += ["--confirm-file", str(confirm_file)]
        if ready_fd is not None:
            cmd += ["--ready-fd", str(ready_fd)]
        cmd += ["--", *argv]
        return cmd, True
    return list(argv), False


class _IncrementalLineFramer:
    """R9-P1-05 & R10-P1-06: Strict O(N) incremental CR/LF line framer splitting on \\r\\n, \\n, and standalone \\r
    without rescanning previously buffered characters.
    """

    def __init__(self) -> None:
        self._parts: list[str] = []
        self._pending_cr: bool = False

    def feed(self, piece: str) -> list[str]:
        if not piece:
            return []
        lines: list[str] = []
        idx = 0
        n = len(piece)
        if self._pending_cr:
            self._pending_cr = False
            if piece[0] == "\n":
                idx = 1
        next_nl = piece.find("\n", idx)
        next_cr = piece.find("\r", idx)
        while idx < n:
            if next_nl != -1 and next_nl < idx:
                next_nl = piece.find("\n", idx)
            if next_cr != -1 and next_cr < idx:
                next_cr = piece.find("\r", idx)
            if next_nl == -1 and next_cr == -1:
                self._parts.append(piece[idx:])
                break
            if next_cr == -1 or (next_nl != -1 and next_nl < next_cr):
                if self._parts:
                    self._parts.append(piece[idx:next_nl])
                    lines.append("".join(self._parts))
                    self._parts.clear()
                else:
                    lines.append(piece[idx:next_nl])
                idx = next_nl + 1
            else:
                if self._parts:
                    self._parts.append(piece[idx:next_cr])
                    lines.append("".join(self._parts))
                    self._parts.clear()
                else:
                    lines.append(piece[idx:next_cr])
                if next_cr + 1 < n:
                    idx = next_cr + 2 if piece[next_cr + 1] == "\n" else next_cr + 1
                else:
                    self._pending_cr = True
                    idx = n
        return lines

    def flush(self) -> list[str]:
        self._pending_cr = False
        if self._parts:
            line = "".join(self._parts)
            self._parts.clear()
            return [line]
        return []


def _split_crlf_lines(buf: str, *, final: bool = False) -> tuple[list[str], str]:
    """R9-P1-05 & R10-P1-06: Shared CR/LF line framer splitting on \\r\\n, \\n, and standalone \\r in O(N)."""
    if not buf:
        return [], ""
    framer = _IncrementalLineFramer()
    lines = framer.feed(buf)
    if final:
        lines.extend(framer.flush())
        return lines, ""
    rem = "".join(framer._parts)
    if framer._pending_cr:
        rem += "\r"
    return lines, rem


def is_structured_attach_error_line(line: str) -> bool:
    """R7-P1-10, R8-P1-07 & R10-P1-04: Match structured CLI image-attachment diagnostics cleanly (including leading UTF-8 BOM)."""
    clean = _ANSI_ESCAPE_RE.sub("", str(line or "")).lstrip("\ufeff")
    return bool(_STRUCTURED_CLI_PREFIX_RE.match(clean) and _IMAGE_ATTACH_ERR_RE.search(clean))


class _StdinEchoFilter:
    """R7-P1-10 & R8-P1-07: Track ONLY confirmed complete stdin echoes following Codex's `user` banner.
    Any structured attachment diagnostic seen during an incomplete/unconfirmed echo is flushed fail-closed!
    """

    def __init__(self, stdin_text: str = "") -> None:
        self._stdin_lines: list[str] = re.split(r"\r\n|\r|\n", stdin_text) if stdin_text else []
        while self._stdin_lines and self._stdin_lines[-1] == "":
            self._stdin_lines.pop()
        self._echo_idx: int | None = None
        self._after_user_banner = False
        self._pending_echo_attach_err = False

    def feed_line_and_check_attach_error(self, line: str) -> bool:
        """Process one stdout/stderr line; return True immediately if a confirmed non-echo attachment error occurred."""
        if not self._stdin_lines:
            return is_structured_attach_error_line(line)

        if self._echo_idx is not None:
            if self._echo_idx < len(self._stdin_lines) and line == self._stdin_lines[self._echo_idx]:
                if is_structured_attach_error_line(line):
                    self._pending_echo_attach_err = True
                self._echo_idx += 1
                if self._echo_idx >= len(self._stdin_lines):
                    # Complete stdin echo confirmed -> clear pending error accumulated inside echo!
                    self._echo_idx = None
                    self._pending_echo_attach_err = False
                return False
            # Echo broke before matching complete stdin -> flush any suppressed diagnostic fail-closed!
            had_pending = self._pending_echo_attach_err
            self._echo_idx = None
            self._pending_echo_attach_err = False
            if had_pending:
                return True

        stripped = line.strip()
        if stripped == "user":
            self._after_user_banner = True
            return False

        if self._after_user_banner and line == self._stdin_lines[0]:
            self._after_user_banner = False
            if len(self._stdin_lines) == 1:
                return False
            self._echo_idx = 1
            self._pending_echo_attach_err = is_structured_attach_error_line(line)
            return False

        if stripped and stripped != "--------":
            self._after_user_banner = False
        return is_structured_attach_error_line(line)

    def finalize_has_unconfirmed_error(self) -> bool:
        """At EOF, if an echo never finished matching full stdin, surface any held diagnostic."""
        return bool(self._echo_idx is not None and self._pending_echo_attach_err)


def detect_cli_attachment_error(log_lines: list[str], *, stdin_text: str = "") -> bool:
    """R7-P1-09, R7-P1-10, R8-P1-07 & R9-P1-05: Scan complete untruncated CLI log lines with unified CR/LF framing."""
    echo_filter = _StdinEchoFilter(stdin_text)
    for raw in log_lines or []:
        text = str(raw)
        sub_lines, _ = _split_crlf_lines(text, final=True)
        if not sub_lines:
            sub_lines = [""]
        for line in sub_lines:
            if echo_filter.feed_line_and_check_attach_error(line):
                return True
    return echo_filter.finalize_has_unconfirmed_error()


class HubRunError(RuntimeError):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def validate_workspace(raw_path: str, allowed_roots: list[Path] | None = None) -> Path:
    text = str(raw_path or "").strip()
    if not text:
        raise ValueError("Workspace path is required.")
    candidate = Path(text).expanduser()
    if not candidate.exists() or not candidate.is_dir():
        raise ValueError(f"Workspace directory not found: {text}")
    resolved = candidate.resolve()

    # Block filesystem roots (e.g. C:\ or /)
    if resolved == resolved.parent:
        raise ValueError("Filesystem root cannot be used as a workspace.")

    # Block sensitive system and credential directories
    low_parts = [p.lower() for p in resolved.parts]
    for p in low_parts:
        if p in SENSITIVE_DIR_NAMES:
            raise ValueError(f"Sensitive credential directory is not allowed: {p}")
    if os.name == "nt":
        if len(low_parts) >= 2 and low_parts[1] in SENSITIVE_WINDOWS_NAMES:
            raise ValueError("Windows system directory cannot be used as a workspace.")
    else:
        posix_low = resolved.as_posix().lower()
        for pref in SENSITIVE_POSIX_PREFIXES:
            if posix_low == pref or posix_low.startswith(pref + "/"):
                raise ValueError("System directory cannot be used as a workspace.")

    if allowed_roots:
        allowed_resolved = [Path(r).expanduser().resolve() for r in allowed_roots]
        ok = False
        for ar in allowed_resolved:
            try:
                resolved.relative_to(ar)
                ok = True
                break
            except ValueError:
                continue
        if not ok:
            raise ValueError("Workspace is outside --allowed-roots policy.")

    return resolved


def _validate_png_indexed_pass(
    pixels: bytes,
    offset: int,
    pw: int,
    ph: int,
    bit_depth: int,
    plte_entries: int,
    name: str,
) -> None:
    """R11-P1-03: Reconstruct filtered PNG scanlines (PNG-3 §9, bpp=1 for indexed) and verify every pixel index < plte_entries."""
    row_bytes = (pw * bit_depth + 7) // 8
    stride = 1 + row_bytes
    prev_row = bytearray(row_bytes)
    cur_row = bytearray(row_bytes)
    mask = (1 << bit_depth) - 1
    pixels_per_byte = 8 // bit_depth
    full_bytes = pw // pixels_per_byte
    rem_pixels = pw % pixels_per_byte

    for row_idx in range(ph):
        base = offset + row_idx * stride
        flt = pixels[base]
        if flt > 4:
            raise ValueError(f"Invalid PNG scanline filter type: {name}")
        raw_start = base + 1
        if flt == 0:
            cur_row[:] = pixels[raw_start : raw_start + row_bytes]
        elif flt == 1:  # Sub (bpp=1)
            a = 0
            for i in range(row_bytes):
                a = (pixels[raw_start + i] + a) & 0xFF
                cur_row[i] = a
        elif flt == 2:  # Up
            for i in range(row_bytes):
                cur_row[i] = (pixels[raw_start + i] + prev_row[i]) & 0xFF
        elif flt == 3:  # Average (bpp=1)
            a = 0
            for i in range(row_bytes):
                b = prev_row[i]
                a = (pixels[raw_start + i] + ((a + b) >> 1)) & 0xFF
                cur_row[i] = a
        else:  # Paeth (bpp=1)
            a = 0
            c = 0
            for i in range(row_bytes):
                b = prev_row[i]
                p = a + b - c
                pa = abs(p - a)
                pb = abs(p - b)
                pc = abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                val = (pixels[raw_start + i] + pr) & 0xFF
                cur_row[i] = val
                a = val
                c = b

        if bit_depth == 8:
            if max(cur_row) >= plte_entries:
                raise ValueError(f"Indexed PNG pixel references out-of-bounds palette entry (>= {plte_entries}): {name}")
        else:
            for bi in range(full_bytes):
                byte_val = cur_row[bi]
                shift = 8 - bit_depth
                while shift >= 0:
                    if ((byte_val >> shift) & mask) >= plte_entries:
                        raise ValueError(f"Indexed PNG pixel references out-of-bounds palette entry (>= {plte_entries}): {name}")
                    shift -= bit_depth
            if rem_pixels:
                byte_val = cur_row[full_bytes]
                shift = 8 - bit_depth
                for _ in range(rem_pixels):
                    if ((byte_val >> shift) & mask) >= plte_entries:
                        raise ValueError(f"Indexed PNG pixel references out-of-bounds palette entry (>= {plte_entries}): {name}")
                    shift -= bit_depth

        prev_row, cur_row = cur_row, prev_row


def _validate_png_bytes(data: bytes, name: str) -> None:
    if len(data) < 33 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"Corrupt or non-PNG screenshot header: {name}")
    pos = 8
    saw_ihdr = False
    saw_plte = False
    plte_entries = 0
    saw_iend = False
    in_idat = False
    idat_closed = False
    idat_parts: list[bytes] = []
    width = height = bit_depth = color_type = interlace = 0

    while pos < len(data):
        if pos + 12 > len(data):
            raise ValueError(f"Truncated PNG chunk header: {name}")
        chunk_len = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_type = data[pos + 4 : pos + 8]
        if not all((65 <= b <= 90) or (97 <= b <= 122) for b in chunk_type):
            raise ValueError(f"Invalid PNG chunk type bytes {chunk_type!r}: {name}")
        chunk_end = pos + 8 + chunk_len
        if chunk_end + 4 > len(data):
            raise ValueError(f"Truncated PNG chunk {chunk_type!r}: {name}")
        chunk_body = data[pos + 8 : chunk_end]
        stored_crc = struct.unpack(">I", data[chunk_end : chunk_end + 4])[0]
        if (zlib.crc32(chunk_type + chunk_body) & 0xFFFFFFFF) != stored_crc:
            raise ValueError(f"Corrupt PNG CRC in chunk {chunk_type!r}: {name}")
        pos = chunk_end + 4

        if not saw_ihdr:
            if chunk_type != b"IHDR" or chunk_len != 13:
                raise ValueError(f"PNG missing valid leading IHDR chunk: {name}")
            width, height, bit_depth, color_type, comp, flt, interlace = struct.unpack(">IIBBBBB", chunk_body)
            if width <= 0 or height <= 0 or width > 32768 or height > 32768 or comp != 0 or flt != 0 or interlace not in (0, 1):
                raise ValueError(f"Invalid PNG IHDR metadata: {name}")
            valid_depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
            if color_type not in valid_depths or bit_depth not in valid_depths[color_type]:
                raise ValueError(f"Invalid PNG color/depth combination: {name}")
            saw_ihdr = True
            continue

        if chunk_type == b"IHDR":
            raise ValueError(f"Duplicate PNG IHDR chunk: {name}")
        if chunk_type == b"PLTE":
            if saw_plte or in_idat or idat_closed:
                raise ValueError(f"Duplicate or misplaced PNG PLTE chunk: {name}")
            # R10-P1-03: Enforce PNG-3 §11.2.3 color-type-specific PLTE constraints!
            if color_type in (0, 4):
                raise ValueError(f"PNG PLTE chunk is forbidden for grayscale color type {color_type}: {name}")
            if chunk_len == 0 or (chunk_len % 3) != 0 or chunk_len > 768:
                raise ValueError(f"Invalid PNG PLTE chunk: {name}")
            entries = chunk_len // 3
            if color_type == 3 and entries > (1 << bit_depth):
                raise ValueError(f"Indexed PNG PLTE entries ({entries}) exceed 2^{bit_depth} limit: {name}")
            plte_entries = entries
            saw_plte = True
        elif chunk_type == b"IDAT":
            if idat_closed:
                raise ValueError(f"Non-contiguous PNG IDAT chunks: {name}")
            in_idat = True
            idat_parts.append(chunk_body)
        else:
            if in_idat:
                idat_closed = True
            if chunk_type == b"IEND":
                if chunk_len != 0 or pos != len(data):
                    raise ValueError(f"Malformed PNG IEND chunk or trailing bytes: {name}")
                saw_iend = True
                break
            # R9-P1-03: Per PNG-3 specification, bit 5 == 0 of byte 0 denotes a critical chunk; reject unknown critical chunks!
            if (chunk_type[0] & 0x20) == 0:
                raise ValueError(f"Unsupported critical PNG chunk {chunk_type!r}: {name}")

    if not saw_ihdr or not saw_iend or not idat_parts:
        raise ValueError(f"Structurally incomplete PNG screenshot (missing IHDR/IDAT/IEND): {name}")
    if color_type == 3 and not saw_plte:
        raise ValueError(f"Indexed PNG missing PLTE chunk: {name}")

    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
    if interlace == 0:
        row_bytes = (width * channels * bit_depth + 7) // 8
        expected_raw = height * (1 + row_bytes)
    else:
        adam7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
        expected_raw = 0
        for x0, y0, dx, dy in adam7:
            pw = (width - x0 + dx - 1) // dx
            ph = (height - y0 + dy - 1) // dy
            if pw > 0 and ph > 0:
                expected_raw += ph * (1 + (pw * channels * bit_depth + 7) // 8)
    if expected_raw <= 0 or expected_raw > 128 * 1024 * 1024:
        raise ValueError(f"PNG decoded dimensions exceed safe bounds: {name}")

    raw_idat = b"".join(idat_parts)
    if not raw_idat:
        raise ValueError(f"PNG contains empty IDAT stream: {name}")
    # R7-P1-08: Strictly bound cumulative zlib decompression BEFORE any flush (never call unbounded decomp.flush()!)
    try:
        decomp = zlib.decompressobj()
        out_parts: list[bytes] = []
        total_out = 0
        for off in range(0, len(raw_idat), 65536):
            chunk = raw_idat[off : off + 65536]
            budget = expected_raw - total_out
            out = decomp.decompress(chunk, budget + 1)
            total_out += len(out)
            if total_out > expected_raw or decomp.unconsumed_tail:
                raise ValueError(f"PNG IDAT decompressed output exceeds expected image size ({expected_raw} bytes): {name}")
            if out:
                out_parts.append(out)
    except zlib.error as exc:
        raise ValueError(f"Corrupt PNG zlib image payload: {name}") from exc
    if not decomp.eof or decomp.unused_data or total_out != expected_raw:
        raise ValueError(f"PNG IDAT payload length/EOF mismatch ({total_out} != {expected_raw}): {name}")
    pixels = b"".join(out_parts)
    # R7-P1-07 & R11-P1-03: Validate scanline filter bytes (and reconstructed indexed pixel bounds per PNG-3 §11.2.3)
    # for BOTH non-interlaced AND Adam7 interlaced PNG images!
    check_indexed_bounds = color_type == 3 and plte_entries < (1 << bit_depth)
    if interlace == 0:
        if check_indexed_bounds:
            _validate_png_indexed_pass(pixels, 0, width, height, bit_depth, plte_entries, name)
        else:
            stride = 1 + ((width * channels * bit_depth + 7) // 8)
            for row_idx in range(height):
                if pixels[row_idx * stride] > 4:
                    raise ValueError(f"Invalid PNG scanline filter type: {name}")
    else:
        pix_off = 0
        for x0, y0, dx, dy in adam7:
            pw = (width - x0 + dx - 1) // dx
            ph = (height - y0 + dy - 1) // dy
            if pw > 0 and ph > 0:
                stride = 1 + ((pw * channels * bit_depth + 7) // 8)
                if check_indexed_bounds:
                    _validate_png_indexed_pass(pixels, pix_off, pw, ph, bit_depth, plte_entries, name)
                else:
                    for row_idx in range(ph):
                        if pixels[pix_off + row_idx * stride] > 4:
                            raise ValueError(f"Invalid interlaced PNG scanline filter type: {name}")
                pix_off += ph * stride


def _build_jpeg_huffman_table(counts: bytes, symbols: bytes, name: str) -> dict[tuple[int, int], int]:
    """R8-P1-06: Validate Kraft inequality (<= 65535; all-1s reserved) and construct canonical JPEG Huffman lookup."""
    total_syms = sum(counts)
    if total_syms == 0 or total_syms > 256 or len(symbols) != total_syms:
        raise ValueError(f"Invalid JPEG DHT symbol count ({total_syms}): {name}")
    code_space = 0
    for bit_len, cnt in enumerate(counts, 1):
        code_space += cnt * (1 << (16 - bit_len))
    if code_space > 65535:
        raise ValueError(f"Oversubscribed JPEG Huffman table (Kraft sum {code_space} > 65535): {name}")
    table: dict[tuple[int, int], int] = {}
    code = 0
    sym_idx = 0
    for bit_len, cnt in enumerate(counts, 1):
        for _ in range(cnt):
            table[(bit_len, code)] = symbols[sym_idx]
            sym_idx += 1
            code += 1
        code <<= 1
    return table


def _decode_baseline_jpeg_scan(
    data: bytes,
    scan_start: int,
    scan_end: int,
    *,
    width: int,
    height: int,
    precision: int,
    sof_components: dict[int, tuple[int, int, int]],
    scan_specs: list[tuple[int, int, int]],
    dht_dc: dict[int, dict[tuple[int, int], int]],
    dht_ac: dict[int, dict[tuple[int, int], int]],
    restart_interval: int,
    name: str,
) -> None:
    """R8-P1-06: Bounded ITU-T T.81 baseline/sequential Huffman entropy decoder verifying scan bitstream decodability."""
    max_h = max(h for h, _v, _tq in sof_components.values())
    max_v = max(v for _h, v, _tq in sof_components.values())
    if len(scan_specs) == 1:
        cid0 = scan_specs[0][0]
        h0, v0, _ = sof_components[cid0]
        mcus_x = (width * h0 + max_h * 8 - 1) // (max_h * 8)
        mcus_y = (height * v0 + max_v * 8 - 1) // (max_v * 8)
        block_schedule = [(1, scan_specs[0][1], scan_specs[0][2])]
    else:
        mcus_x = (width + max_h * 8 - 1) // (max_h * 8)
        mcus_y = (height + max_v * 8 - 1) // (max_v * 8)
        block_schedule = [
            (sof_components[cid][0] * sof_components[cid][1], td, ta)
            for cid, td, ta in scan_specs
        ]
    total_mcus = mcus_x * mcus_y
    if total_mcus <= 0 or total_mcus > 2_000_000:
        raise ValueError(f"JPEG MCU count out of safe decoding bounds ({total_mcus}): {name}")

    max_dc_cat = 11 if precision == 8 else 15
    pos = scan_start
    bit_buf = 0
    bits_left = 0
    expected_rst = 0

    def _refill() -> None:
        nonlocal pos, bit_buf, bits_left
        while bits_left <= 24 and pos < scan_end:
            b = data[pos]
            pos += 1
            if b == 0xFF:
                if pos >= scan_end:
                    raise ValueError(f"Truncated JPEG marker inside scan: {name}")
                nxt = data[pos]
                if nxt == 0x00:
                    pos += 1
                else:
                    # Rewind before marker so caller can inspect RST or boundary
                    pos -= 1
                    break
            bit_buf = (bit_buf << 8) | b
            bits_left += 8

    def _decode_sym(tbl: dict[tuple[int, int], int]) -> int:
        nonlocal bit_buf, bits_left
        code = 0
        for bl in range(1, 17):
            if bits_left == 0:
                _refill()
                if bits_left == 0:
                    raise ValueError(f"Premature EOF in JPEG Huffman bitstream: {name}")
            bits_left -= 1
            bit = (bit_buf >> bits_left) & 1
            # R9-P1-04: Mask consumed high bits to keep bit_buf bounded (<= 32 bits) for strict O(N) performance!
            bit_buf &= (1 << bits_left) - 1
            code = (code << 1) | bit
            sym = tbl.get((bl, code))
            if sym is not None:
                return sym
        raise ValueError(f"Invalid Huffman codeword in JPEG scan bitstream: {name}")

    def _skip_bits(cnt: int) -> None:
        nonlocal bit_buf, bits_left
        while cnt > 0:
            if bits_left == 0:
                _refill()
                if bits_left == 0:
                    raise ValueError(f"Premature EOF reading JPEG magnitude bits: {name}")
            take = min(cnt, bits_left)
            bits_left -= take
            bit_buf &= (1 << bits_left) - 1
            cnt -= take

    def _read_bits(cnt: int) -> int:
        nonlocal bit_buf, bits_left
        val = 0
        rem = cnt
        while rem > 0:
            if bits_left == 0:
                _refill()
                if bits_left == 0:
                    raise ValueError(f"Premature EOF reading JPEG magnitude bits: {name}")
            take = min(rem, bits_left)
            bits_left -= take
            chunk = (bit_buf >> bits_left) & ((1 << take) - 1)
            bit_buf &= (1 << bits_left) - 1
            val = (val << take) | chunk
            rem -= take
        return val

    dc_preds = [0] * len(block_schedule)
    # R12-P1-04: ITU-T T.81 §F.1.1.4 / §B.2.1 signed 11-bit DC range for 8-bit samples is [-1024, 1023]
    dc_min = -(1 << (precision + 2))
    dc_max = (1 << (precision + 2)) - 1

    def _verify_boundary_padding(context_label: str) -> None:
        nonlocal bit_buf, bits_left
        if bits_left >= 8:
            raise ValueError(f"Unconsumed entropy bytes at JPEG {context_label}: {name}")
        if bits_left > 0:
            expected_pad = (1 << bits_left) - 1
            if bit_buf != expected_pad:
                raise ValueError(f"Invalid non-1 padding bits at JPEG {context_label}: {name}")
        bits_left = 0
        bit_buf = 0

    for mcu_idx in range(total_mcus):
        if restart_interval > 0 and mcu_idx > 0 and (mcu_idx % restart_interval) == 0:
            _verify_boundary_padding(f"restart marker RST{expected_rst}")
            for ci in range(len(dc_preds)):
                dc_preds[ci] = 0
            if pos >= scan_end or data[pos] != 0xFF:
                raise ValueError(f"Missing 0xFF marker prefix before JPEG restart marker RST{expected_rst}: {name}")
            while pos < scan_end and data[pos] == 0xFF:
                pos += 1
            if pos >= scan_end or data[pos] != (0xD0 + expected_rst):
                raise ValueError(f"Missing or mismatched JPEG restart marker RST{expected_rst}: {name}")
            pos += 1
            expected_rst = (expected_rst + 1) & 7

        for comp_idx, (n_blocks, td, ta) in enumerate(block_schedule):
            dc_tbl = dht_dc[td]
            ac_tbl = dht_ac[ta]
            pred = dc_preds[comp_idx]
            for _ in range(n_blocks):
                dc_cat = _decode_sym(dc_tbl)
                if dc_cat > max_dc_cat:
                    raise ValueError(f"Invalid JPEG DC category {dc_cat}: {name}")
                if dc_cat > 0:
                    raw_mag = _read_bits(dc_cat)
                    diff = raw_mag if raw_mag >= (1 << (dc_cat - 1)) else raw_mag - ((1 << dc_cat) - 1)
                    pred += diff
                    if pred < dc_min or pred > dc_max:
                        raise ValueError(f"JPEG DC predictor out of T.81 coefficient bounds ({pred} not in [{dc_min}, {dc_max}]): {name}")
                k = 1
                while k < 64:
                    rs = _decode_sym(ac_tbl)
                    if rs == 0x00:  # EOB
                        break
                    run = rs >> 4
                    size = rs & 0x0F
                    if size == 0:
                        if run != 15:
                            raise ValueError(f"Invalid JPEG AC symbol 0x{rs:02X}: {name}")
                        k += 16
                        if k > 64:
                            raise ValueError(f"JPEG AC ZRL coefficient index overflow ({k}): {name}")
                    else:
                        if size > (10 if precision == 8 else 14):
                            raise ValueError(f"Invalid JPEG AC magnitude size {size}: {name}")
                        k += run + 1
                        if k > 64:
                            raise ValueError(f"JPEG AC coefficient index overflow ({k}): {name}")
                        _skip_bits(size)
            dc_preds[comp_idx] = pred

    # R12-P1-04: Verify final scan padding and complete entropy consumption (only T.81 §B.1.1.2 0xFF fill bytes allowed before next marker)
    _verify_boundary_padding("end of scan")
    while pos < scan_end and data[pos] == 0xFF:
        pos += 1
    if pos != scan_end:
        raise ValueError(f"Unconsumed trailing entropy data or unexpected marker in JPEG scan: {name}")


def _validate_jpeg_bytes(data: bytes, name: str) -> None:
    if len(data) < 20 or not data.startswith(b"\xff\xd8"):
        raise ValueError(f"Corrupt or non-JPEG screenshot header: {name}")
    pos = 2
    n = len(data)
    found_sof = False
    sof_marker = 0
    frame_w = frame_h = frame_prec = 0
    found_sos = False
    found_eoi = False
    total_scan_bytes = 0
    restart_interval = 0
    defined_dqt: set[int] = set()
    defined_dht_dc: dict[int, dict[tuple[int, int], int]] = {}
    defined_dht_ac: dict[int, dict[tuple[int, int], int]] = {}
    sof_components: dict[int, tuple[int, int, int]] = {}
    sof_comp_order: list[int] = []
    decoded_components: set[int] = set()

    while pos < n:
        if data[pos] != 0xFF:
            raise ValueError(f"Corrupt JPEG marker alignment at byte {pos}: {name}")
        while pos < n and data[pos] == 0xFF:
            pos += 1
        if pos >= n:
            raise ValueError(f"Truncated JPEG marker: {name}")
        marker = data[pos]
        pos += 1
        if marker == 0xD9:  # EOI
            found_eoi = True
            break
        # R14-P1-03: Reject TEM (0x01), standalone RST (0xD0..0xD7 outside scan), 0x00, repeated SOI (0xD8),
        # and reserved markers (0x02..0xBF) instead of skipping them!
        if marker == 0x00 or marker == 0x01 or (0xD0 <= marker <= 0xD8):
            raise ValueError(f"Unexpected or unsupported baseline JPEG marker 0xFF{marker:02X}: {name}")
        if pos + 2 > n:
            raise ValueError(f"Truncated JPEG segment length: {name}")
        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > n:
            raise ValueError(f"Invalid JPEG segment length {seg_len}: {name}")

        if marker == 0xDD:  # DRI
            if seg_len != 4:
                raise ValueError(f"Invalid JPEG DRI segment length: {name}")
            restart_interval = struct.unpack(">H", data[pos + 2 : pos + 4])[0]
            pos += seg_len
            continue

        if marker == 0xDB:  # DQT (Quantization Table)
            p = pos + 2
            end = pos + seg_len
            if p >= end:
                raise ValueError(f"Empty JPEG DQT segment: {name}")
            while p < end:
                pq_tq = data[p]
                p += 1
                pq, tq = (pq_tq >> 4), (pq_tq & 0x0F)
                # R13-P1-04: ITU-T T.81 §B.2.4.1 — Baseline DCT (8-bit SOF0) permits ONLY 8-bit DQT (Pq=0) with non-zero entries!
                if pq != 0 or tq > 3:
                    raise ValueError(f"Invalid baseline JPEG DQT precision/id (Pq={pq}, Tq={tq}): {name}")
                tbl_size = 64
                if p + tbl_size > end:
                    raise ValueError(f"Truncated JPEG DQT table: {name}")
                if 0 in data[p : p + tbl_size]:
                    raise ValueError(f"Invalid zero quantization value in JPEG DQT table {tq}: {name}")
                defined_dqt.add(tq)
                p += tbl_size
            pos += seg_len
            continue

        if marker == 0xC4:  # DHT (Huffman Table) — R8-P1-06: validate Kraft inequality & build lookup table!
            p = pos + 2
            end = pos + seg_len
            if p >= end:
                raise ValueError(f"Empty JPEG DHT segment: {name}")
            while p < end:
                if p + 17 > end:
                    raise ValueError(f"Truncated JPEG DHT header: {name}")
                tc_th = data[p]
                tc, th = (tc_th >> 4), (tc_th & 0x0F)
                # R14-P1-03: ITU-T T.81 Table B.5 permits ONLY Huffman table IDs 0 and 1 for Baseline DCT (SOF0)!
                if tc not in (0, 1) or th not in (0, 1):
                    raise ValueError(f"Invalid baseline JPEG DHT class/id (Tc={tc}, Th={th}): {name}")
                counts = data[p + 1 : p + 17]
                total_syms = sum(counts)
                sym_start = p + 17
                p = sym_start + total_syms
                if total_syms > 256 or p > end:
                    raise ValueError(f"Truncated or invalid JPEG DHT symbols: {name}")
                symbols = data[sym_start:p]
                # R15-P1-05: Validate ALL declared baseline Huffman symbols during table construction
                # (ITU-T T.81 Tables F.1 & F.2 / libjpeg-turbo jdhuff.c)!
                if tc == 0:
                    if any(sym > 11 for sym in symbols):
                        raise ValueError(f"Invalid baseline JPEG DC Huffman symbol (> 11): {name}")
                else:
                    for sym in symbols:
                        ac_size = sym & 0x0F
                        if sym not in (0x00, 0xF0) and not (1 <= ac_size <= 10):
                            raise ValueError(f"Invalid baseline JPEG AC Huffman symbol 0x{sym:02X}: {name}")
                htbl = _build_jpeg_huffman_table(counts, symbols, name)
                if tc == 0:
                    defined_dht_dc[th] = htbl
                else:
                    defined_dht_ac[th] = htbl
            pos += seg_len
            continue

        if (0xC0 <= marker <= 0xCF) and marker not in (0xC4, 0xC8, 0xCC):
            if found_sof:
                raise ValueError(f"Duplicate JPEG SOF frame header: {name}")
            # R9-P1-03: Reject unsupported non-baseline JPEG frame types (progressive SOF2, extended SOF1, arithmetic, lossless)
            # instead of accepting undecoded scans!
            if marker != 0xC0:
                raise ValueError(f"Unsupported JPEG frame type 0xFF{marker:02X} (only Baseline DCT SOF0 is supported): {name}")
            if seg_len < 8:
                raise ValueError(f"Malformed JPEG SOF segment: {name}")
            precision, h, w, num_comp = struct.unpack(">BHHB", data[pos + 2 : pos + 8])
            if precision != 8 or w <= 0 or h <= 0 or w > 16384 or h > 16384 or num_comp not in (1, 3, 4) or seg_len != 8 + 3 * num_comp:
                raise ValueError(f"Invalid JPEG SOF frame metadata: {name}")
            sof_components.clear()
            sof_comp_order.clear()
            for idx in range(num_comp):
                cid = data[pos + 8 + idx * 3]
                hv = data[pos + 9 + idx * 3]
                tq = data[pos + 10 + idx * 3]
                hs, vs = (hv >> 4), (hv & 0x0F)
                if hs == 0 or vs == 0 or hs > 4 or vs > 4 or tq > 3 or cid in sof_components:
                    raise ValueError(f"Invalid JPEG component sampling/quantization metadata: {name}")
                sof_components[cid] = (hs, vs, tq)
                sof_comp_order.append(cid)
            found_sof = True
            sof_marker = marker
            frame_w, frame_h, frame_prec = w, h, precision
            pos += seg_len
            continue

        if marker == 0xDA:  # SOS
            if not found_sof or seg_len < 6:
                raise ValueError(f"JPEG SOS encountered without valid SOF header: {name}")
            if not defined_dqt or any(tq not in defined_dqt for _h, _v, tq in sof_components.values()):
                raise ValueError(f"JPEG missing required DQT quantization table(s) for frame components: {name}")
            num_scan_comp = data[pos + 2]
            if num_scan_comp < 1 or seg_len != 6 + 2 * num_scan_comp:
                raise ValueError(f"Malformed JPEG SOS header: {name}")
            ss = data[pos + seg_len - 3]
            se = data[pos + seg_len - 2]
            ah_al = data[pos + seg_len - 1]
            # R9-P1-03: Enforce Baseline DCT spectral selection (Ss=0, Se=63, Ah=0, Al=0) on EVERY scan!
            if ss != 0 or se != 63 or ah_al != 0:
                raise ValueError(f"Unsupported non-baseline JPEG SOS parameters (Ss={ss}, Se={se}, AhAl=0x{ah_al:02X}): {name}")
            scan_specs: list[tuple[int, int, int]] = []
            seen_scan_cids: set[int] = set()
            prev_sof_idx = -1
            for idx in range(num_scan_comp):
                cs = data[pos + 3 + idx * 2]
                td_ta = data[pos + 4 + idx * 2]
                td, ta = (td_ta >> 4), (td_ta & 0x0F)
                if cs not in sof_components or cs in seen_scan_cids or cs in decoded_components:
                    raise ValueError(f"JPEG SOS references undefined or duplicate component {cs}: {name}")
                # R13-P1-04: Enforce ascending SOF component order (ITU-T T.81 §B.2.3 / libjpeg-turbo jdmarker.c)!
                cur_sof_idx = sof_comp_order.index(cs)
                if cur_sof_idx <= prev_sof_idx:
                    raise ValueError(f"JPEG SOS component {cs} appears out of SOF frame order: {name}")
                prev_sof_idx = cur_sof_idx
                seen_scan_cids.add(cs)
                # R14-P1-03: ITU-T T.81 Table B.3 permits ONLY Td, Ta in {0, 1} for Baseline DCT (SOF0)!
                if td not in (0, 1) or ta not in (0, 1):
                    raise ValueError(f"Invalid baseline JPEG SOS Huffman selectors (Td={td}, Ta={ta}): {name}")
                if td not in defined_dht_dc:
                    raise ValueError(f"JPEG SOS missing DC Huffman table {td}: {name}")
                if ta not in defined_dht_ac:
                    raise ValueError(f"JPEG SOS missing AC Huffman table {ta}: {name}")
                scan_specs.append((cs, td, ta))
            # R11-P1-03: Enforce ITU-T T.81 §B.2.3 / libjpeg-turbo D_MAX_BLOCKS_IN_MCU <= 10 limit on interleaved scans!
            if len(scan_specs) > 1:
                blocks_per_mcu = sum(sof_components[cid][0] * sof_components[cid][1] for cid, _td, _ta in scan_specs)
                if blocks_per_mcu > 10:
                    raise ValueError(f"Interleaved JPEG scan exceeds 10 blocks per MCU ({blocks_per_mcu}): {name}")
            pos += seg_len
            scan_start = pos
            found_sos = True
            scan_bytes = 0
            while pos < n:
                if data[pos] != 0xFF:
                    scan_bytes += 1
                    pos += 1
                    continue
                # R13-P1-04: Inspect full 0xFF run so legal T.81 §B.1.1.2 marker fill bytes before EOI/next marker
                # are excluded from [scan_start, scan_end) rather than tripping truncated-marker errors in _refill()!
                ff_start = pos
                j = pos
                while j < n and data[j] == 0xFF:
                    j += 1
                if j >= n:
                    raise ValueError(f"Truncated JPEG entropy scan: {name}")
                nxt = data[j]
                if nxt == 0x00:
                    if j != ff_start + 1:
                        raise ValueError(f"Invalid JPEG fill byte before stuffed 0x00: {name}")
                    scan_bytes += 1
                    pos = j + 1
                elif 0xD0 <= nxt <= 0xD7:
                    pos = j + 1
                else:
                    pos = ff_start
                    break
            if scan_bytes <= 0:
                raise ValueError(f"JPEG SOS contains empty image scan payload: {name}")
            _decode_baseline_jpeg_scan(
                data,
                scan_start,
                pos,
                width=frame_w,
                height=frame_h,
                precision=frame_prec,
                sof_components=sof_components,
                scan_specs=scan_specs,
                dht_dc=defined_dht_dc,
                dht_ac=defined_dht_ac,
                restart_interval=restart_interval,
                name=name,
            )
            decoded_components.update(seen_scan_cids)
            total_scan_bytes += scan_bytes
            continue

        # R14-P1-03: Explicit baseline marker allowlist (APP0..APP15 and COM); reject reserved/extension markers (e.g. FF 02)!
        if (0xE0 <= marker <= 0xEF) or marker == 0xFE:
            pos += seg_len
            continue
        raise ValueError(f"Unsupported or reserved baseline JPEG marker 0xFF{marker:02X}: {name}")

    if not found_sof or not found_sos or not found_eoi or total_scan_bytes <= 0 or pos != n or decoded_components != set(sof_components.keys()):
        raise ValueError(f"Structurally incomplete or truncated JPEG screenshot: {name}")


def validate_image_file(path: Path) -> None:
    """P1-06 (R5), R6-P1-07, R7-P1-07/08 & R8-P1-06: Verify PNG/JPEG screenshot is readable and independently decodable."""
    try:
        size = path.stat().st_size
        if size < 16 or size > MAX_IMAGE_BYTES:
            raise ValueError(f"Screenshot has invalid size ({size} bytes): {path.name}")
        data = path.read_bytes()
    except OSError as exc:
        raise ValueError(f"Screenshot file is unreadable: {path.name}") from exc

    ext = path.suffix.lower()
    if ext == ".png":
        _validate_png_bytes(data, path.name)
        return
    if ext in (".jpg", ".jpeg"):
        _validate_jpeg_bytes(data, path.name)
        return
    raise ValueError(f"Unsupported screenshot extension ({ext}; supported: .png, .jpg, .jpeg): {path.name}")


def validate_screenshots(raw_paths: list[str] | None, workspace: Path) -> list[Path]:
    ws_root = workspace.resolve()
    temp_root = Path(tempfile.gettempdir()).resolve()
    validated: list[Path] = []
    for raw in raw_paths or []:
        text = str(raw or "").strip()
        if not text:
            continue
        p = Path(text).expanduser()
        if not p.is_absolute():
            p = ws_root / p
        try:
            resolved = p.resolve()
        except OSError as exc:
            raise ValueError(f"Invalid screenshot path: {text}") from exc
        if not resolved.is_file():
            raise ValueError(f"Screenshot file not found: {text}")
        if resolved.suffix.lower() not in ALLOWED_IMAGE_SUFFIXES:
            raise ValueError(f"Unsupported screenshot extension ({resolved.suffix}): {text}")

        in_allowed = False
        for base in (ws_root, temp_root):
            try:
                resolved.relative_to(base)
                in_allowed = True
                break
            except ValueError:
                continue
        if not in_allowed:
            raise ValueError(f"Screenshot must reside inside workspace or system temp directory: {text}")
        validate_image_file(resolved)
        validated.append(resolved)
    return validated


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    norm = pattern.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    norm = norm.lstrip("/")
    i = 0
    n = len(norm)
    out = ["^"]
    while i < n:
        ch = norm[i]
        if ch == "*":
            if i + 1 < n and norm[i + 1] == "*":
                if i + 2 < n and norm[i + 2] == "/":
                    out.append("(?:.*/)?")
                    i += 3
                else:
                    out.append(".*")
                    i += 2
            else:
                out.append("[^/]*")
                i += 1
        elif ch == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(ch))
            i += 1
    out.append("$")
    return re.compile("".join(out))


def _is_sensitive_bundle_file(rel: Path, skip_dirs: frozenset[str] = DEFAULT_SKIP_DIRS) -> bool:
    """P1-01 & P1-06 & P1-01 (R5): Shared case-insensitive exclusion of secret/credential dirs, files, and skipped dirs."""
    skip_lower = {d.lower() for d in skip_dirs}
    for part in rel.parts[:-1]:
        pl = part.lower()
        if pl in skip_lower or pl in MANDATORY_SENSITIVE_DIRS or pl.endswith(".egg-info"):
            return True
    if len(rel.parts) >= 2 and rel.parts[0].lower() == "docs" and rel.parts[1].lower() == "superpowers":
        return True
    return is_sensitive_path(rel)


def build_source_bundle(
    workspace: Path,
    include_globs: list[str] | None = None,
    exclude_dirs: list[str] | None = None,
    max_bytes: int = DEFAULT_MAX_BUNDLE_BYTES,
    *,
    verify_git_ref: str | None = None,
) -> dict[str, Any]:
    root = Path(workspace).resolve()
    if not root.is_dir():
        raise ValueError(f"Workspace not found: {workspace}")
    # R6-P1-01: Refuse bundling when the resolved workspace root OR any ancestor is a mandatory sensitive directory!
    sens_anc = find_sensitive_ancestor(root)
    if sens_anc is not None:
        raise ValueError(f"Workspace is inside sensitive directory '{sens_anc}' and cannot be bundled.")

    # P1-04: Validate max_bytes strictly instead of silently raising small caller-specified caps!
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 100:
        raise ValueError("max_bytes must be an integer >= 100.")
    cap = max_bytes

    globs = [str(g).strip() for g in (include_globs or []) if str(g).strip()]
    if not globs:
        globs = ["**/*"]
    matchers = [_glob_to_regex(g) for g in globs]
    skip_dirs = (
        DEFAULT_SKIP_DIRS
        | MANDATORY_SENSITIVE_DIRS
        | frozenset(str(d).strip() for d in (exclude_dirs or []) if str(d).strip())
    )
    skip_dirs_lower = frozenset(d.lower() for d in skip_dirs)

    files_meta: list[dict[str, Any]] = []
    unreadable_files: list[str] = []
    parts: list[str] = []
    bundled_raw_shas: dict[str, str] = {}
    total_bytes = 0
    truncated = False

    # P1-03: Capture os.walk directory enumeration errors instead of silently dropping inaccessible subtrees!
    def _on_walk_error(err: OSError) -> None:
        bad_path = getattr(err, "filename", None)
        if bad_path:
            try:
                rel_bad = Path(bad_path).resolve().relative_to(root).as_posix()
            except Exception:
                rel_bad = str(bad_path)
        else:
            rel_bad = str(err)
        unreadable_files.append(rel_bad)

    for dirpath, dirnames, filenames in os.walk(root, topdown=True, onerror=_on_walk_error, followlinks=False):
        cur_dir = Path(dirpath)
        rel_dir = cur_dir.relative_to(root)
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d.lower() not in skip_dirs_lower
            and not d.lower().endswith(".egg-info")
            and not (tuple(p.lower() for p in rel_dir.parts) == ("docs",) and d.lower() == "superpowers")
        )
        for fname in sorted(filenames):
            path = cur_dir / fname
            rel = path.relative_to(root)
            rel_posix = rel.as_posix()
            if path.suffix.lower() in BINARY_SUFFIXES or _is_sensitive_bundle_file(rel, skip_dirs):
                continue
            if not any(m.match(rel_posix) for m in matchers):
                continue
            try:
                resolved = path.resolve()
                resolved_rel = resolved.relative_to(root)
            except ValueError:
                continue
            except OSError:
                unreadable_files.append(rel_posix)
                continue
            # P1-01: Re-apply mandatory sensitive-file & binary exclusions to the resolved symlink target!
            if resolved.suffix.lower() in BINARY_SUFFIXES or _is_sensitive_bundle_file(resolved_rel, skip_dirs):
                continue
            if not resolved.is_file():
                continue

            try:
                raw = resolved.read_bytes()
            except OSError:
                unreadable_files.append(rel_posix)
                continue
            enc = detect_text_encoding(raw, resolved.suffix)
            if enc is None:
                continue
            if enc == "__ambiguous__":
                unreadable_files.append(f"{rel_posix} (ambiguous encoding / NUL bytes)")
                continue
            try:
                text = raw.decode(enc, errors="strict")
            except UnicodeError:
                unreadable_files.append(f"{rel_posix} (invalid {enc})")
                continue
            if "\x00" in text:
                unreadable_files.append(f"{rel_posix} (unexpected NUL character in decoded {enc} text)")
                continue
            # Normalize CRLF/CR to LF for deterministic byte accounting
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            block = f"\n===== FILE: {rel_posix} =====\n{text}\n"
            block_bytes = len(block.encode("utf-8"))
            # P1-04: Account for the exact '\n' separator inserted by '\n'.join(parts)
            sep_bytes = 1 if parts else 0
            if total_bytes + sep_bytes + block_bytes > cap:
                truncated = True
                break
            total_bytes += sep_bytes + block_bytes
            files_meta.append({"path": rel_posix, "bytes": len(raw)})
            bundled_raw_shas[rel_posix] = hashlib.sha1(f"blob {len(raw)}\0".encode("ascii") + raw).hexdigest()
            parts.append(block)
        if truncated:
            break

    # R15-P1-03: Verify matched release manifest against Git tree (catching sparse-checkout / skip-worktree omissions
    # automatically, and enforcing exact Git blob SHA-1 content identity when verify_git_ref is pinned)!
    ref_arg = str(verify_git_ref or "").strip() or None
    has_enclosing_git = any((p / ".git").exists() for p in (root, *root.parents))
    if not truncated and (ref_arg is not None or has_enclosing_git):
        target_ref = ref_arg or "HEAD"
        try:
            chk_ref = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "--verify", "--quiet", f"{target_ref}^{{commit}}"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if chk_ref.returncode != 0:
                if ref_arg is not None:
                    unreadable_files.append(f".git (unresolved pinned git ref {ref_arg})")
            else:
                lt = subprocess.run(
                    ["git", "-C", str(root), "ls-tree", "-r", "-z", target_ref, "--", "."],
                    capture_output=True,
                    timeout=20,
                    check=False,
                )
                if lt.returncode != 0:
                    if ref_arg is not None:
                        unreadable_files.append(f".git (git ls-tree failed for {target_ref})")
                else:
                    expected_tree_shas: dict[str, str] = {}
                    for raw_ent in lt.stdout.split(b"\x00"):
                        if not raw_ent:
                            continue
                        tab_i = raw_ent.find(b"\t")
                        if tab_i <= 0:
                            continue
                        meta = raw_ent[:tab_i].decode("ascii", errors="replace").split()
                        rel_str = raw_ent[tab_i + 1 :].decode("utf-8", errors="replace")
                        if len(meta) != 3:
                            continue
                        mode_s, obj_type, blob_sha = meta
                        if obj_type != "blob" or mode_s == "160000":
                            continue
                        rel_p = Path(rel_str)
                        rel_posix = rel_p.as_posix()
                        if any(
                            part.lower() in skip_dirs_lower or part.lower().endswith(".egg-info")
                            for part in rel_p.parts[:-1]
                        ):
                            continue
                        if len(rel_p.parts) >= 2 and rel_p.parts[0].lower() == "docs" and rel_p.parts[1].lower() == "superpowers":
                            continue
                        if rel_p.suffix.lower() in BINARY_SUFFIXES or _is_sensitive_bundle_file(rel_p, skip_dirs):
                            continue
                        if not any(m.match(rel_posix) for m in matchers):
                            continue
                        expected_tree_shas[rel_posix] = blob_sha
                    if ref_arg is not None and bundled_raw_shas:
                        # Compute Git-filter-aware object hashes (respecting core.autocrlf / .gitattributes on Windows!)
                        bundled_paths = sorted(bundled_raw_shas.keys())
                        ho = subprocess.run(
                            ["git", "-c", "core.quotepath=false", "-C", str(root), "hash-object", "--stdin-paths"],
                            input=("\n".join(bundled_paths) + "\n").encode("utf-8"),
                            capture_output=True,
                            timeout=20,
                            check=False,
                        )
                        if ho.returncode == 0:
                            ho_lines = ho.stdout.decode("ascii", errors="replace").splitlines()
                            if len(ho_lines) == len(bundled_paths):
                                for bp, gh in zip(bundled_paths, ho_lines):
                                    bundled_raw_shas[bp] = gh.strip()
                        else:
                            unreadable_files.append(f".git (git hash-object failed for pinned ref {target_ref[:12]})")
                    for rel_posix, blob_sha in expected_tree_shas.items():
                        if rel_posix not in bundled_raw_shas:
                            if ref_arg is not None or not (root / rel_posix).exists():
                                unreadable_files.append(f"{rel_posix} (missing from workspace / sparse checkout omission)")
                        elif ref_arg is not None and bundled_raw_shas[rel_posix] != blob_sha:
                            unreadable_files.append(f"{rel_posix} (workspace content differs from pinned commit {target_ref[:12]})")
                    if ref_arg is not None:
                        for extra_rel in sorted(bundled_raw_shas.keys()):
                            if extra_rel not in expected_tree_shas:
                                unreadable_files.append(f"{extra_rel} (untracked file absent from pinned commit {target_ref[:12]})")
        except Exception:
            if ref_arg is not None:
                unreadable_files.append(f".git (git verification failed for pinned ref {ref_arg})")

    content = "\n".join(parts)
    return {
        "file_count": len(files_meta),
        "total_bytes": len(content.encode("utf-8")),
        "truncated": truncated,
        "unreadable_files": unreadable_files,
        "files": files_meta,
        "content": content,
    }


def parse_gate_report(
    markdown: str,
    mode: str,
    *,
    expected_screenshots: list[Any] | None = None,
    log_lines: list[str] | None = None,
    has_attachment_error: bool = False,
    stdin_text: str = "",
) -> dict[str, Any]:
    """P1-02..P1-06 (R5) & R7-P1-09/10: Parse authoritative gate verdicts strictly for final_gate,
    enforcing explicit VISUAL_GATE: PASS and monotonic structured CLI attachment-error status.
    """
    if mode != "final_gate":
        return {"verdict": None, "p0_count": None, "p1_count": None}

    text = str(markdown or "")
    # P1-04: Split strictly on ASCII line endings ONLY so regex and footer validation use the EXACT same line boundaries!
    raw_lines = re.split(r"\r\n|\r|\n", text)
    verdict_re = re.compile(r"^\s*(?:\*{0,2}|`?)GATE_VERDICT\s*:\s*(PASS|FAIL)(?:\*{0,2}|`?)\s*$", flags=re.IGNORECASE)
    p0_re = re.compile(r"^\s*(?:\*{0,2}|`?)P0_COUNT\s*:\s*(\d+)(?:\*{0,2}|`?)\s*$", flags=re.IGNORECASE)
    p1_re = re.compile(r"^\s*(?:\*{0,2}|`?)P1_COUNT\s*:\s*(\d+)(?:\*{0,2}|`?)\s*$", flags=re.IGNORECASE)
    vis_re = re.compile(r"^\s*(?:\*{0,2}|`?)VISUAL_GATE\s*:\s*(PASS|FAIL(?:ED)?|REJECT(?:ED)?)(?:\*{0,2}|`?)\s*$", flags=re.IGNORECASE)

    verdicts: list[str] = []
    explicit_p0_all: list[int] = []
    explicit_p1_all: list[int] = []
    visual_verdicts: list[str] = []
    for ln in raw_lines:
        mv = verdict_re.fullmatch(ln)
        if mv:
            verdicts.append(mv.group(1).upper())
        m0 = p0_re.fullmatch(ln)
        if m0:
            explicit_p0_all.append(int(m0.group(1)))
        m1 = p1_re.fullmatch(ln)
        if m1:
            explicit_p1_all.append(int(m1.group(1)))
        mvis = vis_re.fullmatch(ln)
        if mvis:
            v_raw = mvis.group(1).upper()
            visual_verdicts.append("PASS" if v_raw == "PASS" else "FAIL")

    # Strip trailing blank lines ONLY (preserving internal blank lines so the 3-line footer MUST be contiguous!)
    trimmed = list(raw_lines)
    while trimmed and not trimmed[-1].strip():
        trimmed.pop()

    footer_verdict_m = verdict_re.fullmatch(trimmed[-1]) if trimmed else None
    footer_verdict = footer_verdict_m.group(1).upper() if footer_verdict_m else None
    footer_p0: int | None = None
    footer_p1: int | None = None
    if footer_verdict is not None and len(trimmed) >= 3:
        l1, l2 = trimmed[-3], trimmed[-2]
        m_a0, m_b1 = p0_re.fullmatch(l1), p1_re.fullmatch(l2)
        m_a1, m_b0 = p1_re.fullmatch(l1), p0_re.fullmatch(l2)
        if m_a0 and m_b1:
            footer_p0 = int(m_a0.group(1))
            footer_p1 = int(m_b1.group(1))
        elif m_a1 and m_b0:
            footer_p1 = int(m_a1.group(1))
            footer_p0 = int(m_b0.group(1))

    # Informational counts for reporting/FAIL only (NEVER used to authorize PASS!)
    p0_count: int | None = footer_p0
    p1_count: int | None = footer_p1
    if p0_count is None:
        if explicit_p0_all:
            p0_count = explicit_p0_all[-1]
        else:
            m_tbl0 = re.search(r"\|\s*P0[^|\n]*\|\s*\*{0,2}(\d+)\*{0,2}\s*\|", text, flags=re.IGNORECASE)
            if m_tbl0:
                p0_count = int(m_tbl0.group(1))
    if p1_count is None:
        if explicit_p1_all:
            p1_count = explicit_p1_all[-1]
        else:
            m_tbl1 = re.search(r"\|\s*P1[^|\n]*\|\s*\*{0,2}(\d+)\*{0,2}\s*\|", text, flags=re.IGNORECASE)
            if m_tbl1:
                p1_count = int(m_tbl1.group(1))

    if not verdicts or len(verdicts) > 1:
        verdict = "INVALID"
    elif verdicts[0] == "PASS":
        # Fail-closed for PASS: MUST derive exclusively from the validated contiguous 3-line trailing footer!
        if footer_verdict != "PASS" or footer_p0 is None or footer_p1 is None:
            verdict = "INVALID"
        elif footer_p0 > 0 or footer_p1 > 0:
            verdict = "FAIL"
        else:
            verdict = "PASS"
    else:
        verdict = "FAIL"

    # R8-P1-10: ALWAYS honor explicit visual rejection even when expected_screenshots is empty!
    if "FAIL" in visual_verdicts and verdict != "INVALID":
        verdict = "FAIL"

    # P1-06 (R5) & R7-P1-09/10: Enforce explicit VISUAL_GATE: PASS and structured CLI attachment errors
    # (never falsely failing on reviewer prose discussing attachment-error handling or echoed source bundles!)
    if expected_screenshots:
        attach_err = bool(has_attachment_error) or (
            detect_cli_attachment_error(log_lines, stdin_text=stdin_text) if log_lines else False
        )
        if attach_err:
            verdict = "INVALID"
        elif "FAIL" in visual_verdicts:
            verdict = "FAIL"
        elif verdict == "PASS":
            if len(visual_verdicts) != 1 or visual_verdicts[0] != "PASS":
                verdict = "INVALID"

    return {"verdict": verdict, "p0_count": p0_count, "p1_count": p1_count}


def _resolve_trusted_executable(raw_exe: str) -> str | None:
    """R9-P0-01: Resolve any discovered executable to an absolute trusted path BEFORE spawning in cwd=workspace."""
    text = str(raw_exe or "").strip()
    if not text:
        return None
    p = Path(text).expanduser()
    if p.is_file():
        return str(p.resolve())
    found = shutil.which(text)
    if found and Path(found).is_file():
        return str(Path(found).resolve())
    return None


def detect_codex_cli(codex_cmd_override: list[str] | None = None) -> dict[str, Any]:
    if codex_cmd_override:
        cmd_list = list(codex_cmd_override)
        resolved0 = _resolve_trusted_executable(cmd_list[0])
        if resolved0 is not None:
            cmd_list[0] = resolved0
        return {
            "found": True,
            "cmd": cmd_list,
            "path": cmd_list[0],
            "version": "override",
            "capabilities": {
                "supports_effort": True,
                "supports_no_subagents": True,
                "supports_approve_for_me": True,
            },
        }

    candidate: str | None = None
    env_bin = os.environ.get("CODEX_BIN", "").strip()
    if env_bin:
        candidate = _resolve_trusted_executable(env_bin)
    if not candidate:
        which_codex = shutil.which("codex")
        if which_codex:
            candidate = _resolve_trusted_executable(which_codex)
    if not candidate and os.name == "nt":
        winapps_alias = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps" / "codex.exe"
        if winapps_alias.is_file():
            candidate = str(winapps_alias.resolve())
    if not candidate and os.name == "nt":
        matches = sorted(glob.glob(r"C:\Program Files\WindowsApps\OpenAI.Codex_*\app\resources\codex.exe"))
        if matches:
            candidate = str(Path(matches[-1]).resolve())
    if not candidate and os.name == "nt":
        try:
            ap = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "(Get-AppxPackage -Name 'OpenAI.Codex' -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty InstallLocation)",
                ],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            install_loc = (ap.stdout or "").strip()
            if install_loc:
                cand_exe = Path(install_loc) / "app" / "resources" / "codex.exe"
                if cand_exe.is_file():
                    candidate = str(cand_exe.resolve())
        except Exception:
            pass

    if not candidate or not Path(candidate).is_absolute():
        return {
            "found": False,
            "cmd": [],
            "path": None,
            "version": None,
            "capabilities": {
                "supports_effort": False,
                "supports_no_subagents": False,
                "supports_approve_for_me": False,
            },
        }

    version = None
    caps = {
        "supports_effort": True,
        "supports_no_subagents": True,
        "supports_approve_for_me": True,
    }
    try:
        vp = subprocess.run([candidate, "--version"], capture_output=True, text=True, timeout=5, check=False)
        if vp.returncode == 0 and vp.stdout.strip():
            version = vp.stdout.strip().splitlines()[0][:80]
    except Exception:
        pass
    try:
        hp = subprocess.run([candidate, "exec", "--help"], capture_output=True, text=True, timeout=5, check=False)
        help_txt = (hp.stdout or "") + (hp.stderr or "")
        if help_txt.strip():
            caps["supports_effort"] = "--effort" in help_txt
            caps["supports_no_subagents"] = "--no-subagents" in help_txt
            caps["supports_approve_for_me"] = "--approve-for-me" in help_txt
    except Exception:
        pass

    return {
        "found": True,
        "cmd": [candidate],
        "path": candidate,
        "version": version,
        "capabilities": caps,
    }


if os.name == "nt":
    from ctypes import wintypes

    class _JobBasicAccountingInfo(ctypes.Structure):
        _fields_ = [
            ("TotalUserTime", ctypes.c_int64),
            ("TotalKernelTime", ctypes.c_int64),
            ("ThisPeriodTotalUserTime", ctypes.c_int64),
            ("ThisPeriodTotalKernelTime", ctypes.c_int64),
            ("TotalPageFaultCount", ctypes.c_uint32),
            ("TotalProcesses", ctypes.c_uint32),
            ("ActiveProcesses", ctypes.c_uint32),
            ("TotalTerminatedProcesses", ctypes.c_uint32),
        ]

    class _JobBasicLimitInfo(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", ctypes.c_uint32),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", ctypes.c_uint32),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", ctypes.c_uint32),
            ("SchedulingClass", ctypes.c_uint32),
        ]

    class _IoCounters(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JobExtendedLimitInfo(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JobBasicLimitInfo),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _StartupInfoW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR),
            ("dwX", wintypes.DWORD),
            ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD),
            ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD),
            ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE),
            ("hStdError", wintypes.HANDLE),
        ]

    class _StartupInfoExW(ctypes.Structure):
        _fields_ = [
            ("StartupInfo", _StartupInfoW),
            ("lpAttributeList", ctypes.c_void_p),
        ]

    class _ProcessInformation(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE),
            ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD),
            ("dwThreadId", wintypes.DWORD),
        ]

    _PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x00020002
    _EXTENDED_STARTUPINFO_PRESENT = 0x00080000
    _CREATE_SUSPENDED = 0x00000004

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _kernel32.SetInformationJobObject.restype = wintypes.BOOL
    _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _kernel32.TerminateJobObject.restype = wintypes.BOOL
    _kernel32.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.QueryInformationJobObject.restype = wintypes.BOOL
    _kernel32.InitializeProcThreadAttributeList.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    _kernel32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
    _kernel32.UpdateProcThreadAttribute.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    _kernel32.UpdateProcThreadAttribute.restype = wintypes.BOOL
    _kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    _kernel32.DeleteProcThreadAttributeList.restype = None
    _kernel32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.c_void_p,
        ctypes.POINTER(_ProcessInformation),
    ]
    _kernel32.CreateProcessW.restype = wintypes.BOOL
    _kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
    _kernel32.ResumeThread.restype = wintypes.DWORD
    _kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _kernel32.WaitForSingleObject.restype = wintypes.DWORD
    _kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    _kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _kernel32.TerminateProcess.restype = wintypes.BOOL
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL

    class _WinJobProcess:
        """P1-03 & P1-05 (R5): Windows subprocess launched CREATE_SUSPENDED with STARTUPINFOEXW PROC_THREAD_ATTRIBUTE_HANDLE_LIST
        (strict per-process handle allowlist preventing cross-run pipe inheritance) and Job assignment BEFORE ResumeThread!
        """

        def __init__(self, argv: list[str], cwd: Path, job_handle: int) -> None:
            self._lock = threading.Lock()
            self._handle: int | None = None
            self._job_handle: int = job_handle
            self.returncode: int | None = None
            self.pid: int = 0
            self.stdin: Any = None
            self.stdout: Any = None

            in_r, in_w = os.pipe()
            out_r, out_w = os.pipe()
            in_r_open = True
            in_w_open = True
            out_r_open = True
            out_w_open = True
            h_proc: int | None = None
            h_thread: int | None = None
            attr_buf: Any = None
            attr_initialized = False
            try:
                h_in_r = msvcrt.get_osfhandle(in_r)
                h_out_w = msvcrt.get_osfhandle(out_w)
                os.set_handle_inheritable(msvcrt.get_osfhandle(in_w), False)
                os.set_handle_inheritable(msvcrt.get_osfhandle(out_r), False)

                # Build PROC_THREAD_ATTRIBUTE_HANDLE_LIST containing ONLY this run's child stdin/stdout handles!
                attr_size = ctypes.c_size_t(0)
                _kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(attr_size))
                if attr_size.value == 0:
                    err = ctypes.get_last_error()
                    raise OSError(err, f"InitializeProcThreadAttributeList size query failed ({err})")
                attr_buf = ctypes.create_string_buffer(attr_size.value)
                attr_ptr = ctypes.cast(attr_buf, ctypes.c_void_p)
                if not _kernel32.InitializeProcThreadAttributeList(attr_ptr, 1, 0, ctypes.byref(attr_size)):
                    err = ctypes.get_last_error()
                    raise OSError(err, f"InitializeProcThreadAttributeList failed ({err})")
                attr_initialized = True

                handle_array = (wintypes.HANDLE * 2)(h_in_r, h_out_w)
                if not _kernel32.UpdateProcThreadAttribute(
                    attr_ptr,
                    0,
                    _PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                    ctypes.byref(handle_array),
                    ctypes.sizeof(handle_array),
                    None,
                    None,
                ):
                    err = ctypes.get_last_error()
                    raise OSError(err, f"UpdateProcThreadAttribute(HANDLE_LIST) failed ({err})")

                si_ex = _StartupInfoExW()
                si_ex.StartupInfo.cb = ctypes.sizeof(si_ex)
                si_ex.StartupInfo.dwFlags = 0x00000100  # STARTF_USESTDHANDLES
                si_ex.StartupInfo.hStdInput = h_in_r
                si_ex.StartupInfo.hStdOutput = h_out_w
                si_ex.StartupInfo.hStdError = h_out_w
                si_ex.lpAttributeList = attr_ptr

                pi = _ProcessInformation()
                cmdline_buf = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
                with _WIN_SPAWN_LOCK:
                    os.set_handle_inheritable(h_in_r, True)
                    os.set_handle_inheritable(h_out_w, True)
                    try:
                        ok = _kernel32.CreateProcessW(
                            None,
                            cmdline_buf,
                            None,
                            None,
                            True,
                            _CREATE_SUSPENDED | _EXTENDED_STARTUPINFO_PRESENT,
                            None,
                            str(cwd),
                            ctypes.byref(si_ex),
                            ctypes.byref(pi),
                        )
                        last_err = ctypes.get_last_error() if not ok else 0
                    finally:
                        os.close(in_r)
                        in_r_open = False
                        os.close(out_w)
                        out_w_open = False

                if not ok:
                    raise OSError(last_err, f"CreateProcessW failed with Win32 error {last_err}")

                h_proc = int(pi.hProcess)
                h_thread = int(pi.hThread)
                self.pid = int(pi.dwProcessId)

                if not _kernel32.AssignProcessToJobObject(job_handle, h_proc):
                    err = ctypes.get_last_error()
                    _kernel32.TerminateProcess(h_proc, 1)
                    raise RuntimeError(f"Failed to assign subprocess to Windows Job Object (Win32 error {err}).")

                if _kernel32.ResumeThread(h_thread) == 0xFFFFFFFF:
                    err = ctypes.get_last_error()
                    _kernel32.TerminateJobObject(job_handle, 1)
                    raise RuntimeError(f"Failed to resume Job-contained subprocess (Win32 error {err}).")

                _kernel32.CloseHandle(h_thread)
                h_thread = None

                self._handle = h_proc
                h_proc = None
                self.stdin = os.fdopen(in_w, "wb")
                in_w_open = False
                self.stdout = os.fdopen(out_r, "rb")
                out_r_open = False
            except Exception:
                if h_thread:
                    _kernel32.CloseHandle(h_thread)
                if h_proc:
                    _kernel32.TerminateProcess(h_proc, 1)
                    _kernel32.CloseHandle(h_proc)
                if in_r_open:
                    os.close(in_r)
                if in_w_open:
                    os.close(in_w)
                if out_r_open:
                    os.close(out_r)
                if out_w_open:
                    os.close(out_w)
                raise
            finally:
                if attr_initialized and attr_buf is not None:
                    _kernel32.DeleteProcThreadAttributeList(ctypes.cast(attr_buf, ctypes.c_void_p))

        def poll(self) -> int | None:
            with self._lock:
                if self.returncode is not None:
                    return self.returncode
                if not self._handle:
                    return None
                res = _kernel32.WaitForSingleObject(self._handle, 0)
                if res == 0:
                    code = wintypes.DWORD(0)
                    _kernel32.GetExitCodeProcess(self._handle, ctypes.byref(code))
                    self.returncode = int(code.value)
                    return self.returncode
                return None

        def wait(self, timeout: float | None = None) -> int:
            existing = self.poll()
            if existing is not None:
                return existing
            with self._lock:
                h_proc = self._handle
            if not h_proc:
                return self.returncode if self.returncode is not None else -1
            wait_ms = 0xFFFFFFFF if timeout is None else max(0, int(timeout * 1000))
            res = _kernel32.WaitForSingleObject(h_proc, wait_ms)
            if res == 0x00000102:  # WAIT_TIMEOUT
                raise subprocess.TimeoutExpired(cmd="win-job-proc", timeout=timeout or 0.0)
            code = wintypes.DWORD(0)
            _kernel32.GetExitCodeProcess(h_proc, ctypes.byref(code))
            with self._lock:
                self.returncode = int(code.value)
                return self.returncode

        def terminate(self) -> None:
            with self._lock:
                h_proc = self._handle
            if h_proc:
                _kernel32.TerminateProcess(h_proc, 1)

        def kill(self) -> None:
            self.terminate()

        def close_handle(self) -> None:
            with self._lock:
                h_proc = self._handle
                self._handle = None
            if h_proc:
                try:
                    _kernel32.CloseHandle(h_proc)
                except Exception:
                    pass


class _ProcessTreeHandle:
    """P1-05, P1-03 & P1-04 (R5): Fail-closed cross-platform process-tree owner (Win32 Job Object / POSIX PGID + setsid survivor tracking + sentinel pipe)."""

    def __init__(
        self,
        proc: Any,
        job_handle: int | None = None,
        *,
        preassigned: bool = False,
        run_marker: str | None = None,
        sentinel_r: int | None = None,
        uses_containment_wrapper: bool = False,
        containment_confirm_file: Path | None = None,
        ready_r: int | None = None,
        spawn_boot_ticks: int | None = None,
    ) -> None:
        self.proc = proc
        self.pid: int | None = getattr(proc, "pid", None)
        self._lock = threading.Lock()
        self._job_handle: int | None = None
        self._closed = False
        self._pgid: int | None = None
        self._run_marker: str | None = run_marker
        self._sentinel_r: int | None = sentinel_r
        self._sentinel_eof: bool = False
        self._uses_containment_wrapper: bool = uses_containment_wrapper
        self._containment_confirm_file: Path | None = containment_confirm_file
        self._ready_r: int | None = ready_r
        self._ready_seen: bool = False
        self._subreaper_cleanup_verified: bool = False
        self._spawn_boot_ticks: int | None = (
            spawn_boot_ticks
            if spawn_boot_ticks is not None
            else (_current_linux_boot_ticks() if os.name != "nt" else None)
        )
        self._containment_failed = False

        if os.name == "nt":
            raw_proc_handle = getattr(proc, "_handle", None)
            if preassigned and job_handle:
                self._job_handle = job_handle
            elif raw_proc_handle is not None:
                if not job_handle:
                    self._containment_failed = True
                else:
                    try:
                        ok = bool(_kernel32.AssignProcessToJobObject(job_handle, int(raw_proc_handle)))
                        if ok:
                            self._job_handle = job_handle
                        else:
                            _kernel32.CloseHandle(job_handle)
                            self._containment_failed = True
                    except Exception:
                        try:
                            _kernel32.CloseHandle(job_handle)
                        except Exception:
                            pass
                        self._containment_failed = True
            elif job_handle:
                try:
                    _kernel32.CloseHandle(job_handle)
                except Exception:
                    pass
        else:
            if isinstance(self.pid, int) and self.pid > 0:
                self._pgid = self.pid

    def _sentinel_pipe_closed(self) -> bool:
        """R6-P1-04 & R7-P1-01: Return True ONLY when sentinel pipe EOF is confirmed (supports high FDs via poll(), fails CLOSED on OSError/ValueError)."""
        if self._sentinel_r is None:
            return True
        if self._sentinel_eof:
            return True
        try:
            if hasattr(select, "poll"):
                poller = select.poll()
                poller.register(self._sentinel_r, select.POLLIN | select.POLLHUP | select.POLLERR)
                events = poller.poll(0)
                if not events:
                    return False
                ev_mask = events[0][1]
                if ev_mask & getattr(select, "POLLNVAL", 0):
                    return False
            else:
                ready, _, _ = select.select([self._sentinel_r], [], [], 0.0)
                if not ready:
                    return False
            data = os.read(self._sentinel_r, 1)
            if data == b"":
                self._sentinel_eof = True
                return True
            return False
        except (OSError, ValueError):
            return False

    def _find_posix_survivors(self, *, proc_root: Path = Path("/proc")) -> set[int] | None:
        """P1-04 (R5), R6-P1-04 & R7-P1-05: Discover surviving POSIX descendants across PPID chains, PGID,
        and setsid() sessions, failing CLOSED (returning None) on inspection errors or empty/incomplete process listings.
        """
        if os.name == "nt":
            return set()
        my_pid = os.getpid()
        getuid_fn = getattr(os, "getuid", None)
        my_uid = getuid_fn() if callable(getuid_fn) else None
        survivors: set[int] = set()
        children_by_ppid: dict[int, list[int]] = {}
        marker_needle = f"CODEX_HUB_RUN_MARKER={self._run_marker}".encode("utf-8") if self._run_marker else None
        if proc_root.is_dir():
            try:
                saw_self = False
                for entry in proc_root.iterdir():
                    if not entry.name.isdigit():
                        continue
                    pid = int(entry.name)
                    if pid == my_pid:
                        saw_self = True
                        continue
                    try:
                        st = entry.stat()
                    except (FileNotFoundError, ProcessLookupError):
                        continue
                    except OSError:
                        return None
                    same_uid = (my_uid is None) or (getattr(st, "st_uid", my_uid) == my_uid)
                    try:
                        stat_txt = (entry / "stat").read_text(encoding="utf-8", errors="ignore")
                    except (FileNotFoundError, ProcessLookupError):
                        continue
                    except OSError:
                        if same_uid:
                            return None
                        continue
                    rparen = stat_txt.rfind(")")
                    if rparen == -1:
                        if same_uid:
                            return None
                        continue
                    fields = stat_txt[rparen + 2 :].split()
                    if len(fields) < 3:
                        if same_uid:
                            return None
                        continue
                    if fields[0] == "Z":
                        continue
                    try:
                        ppid = int(fields[1])
                        pgid = int(fields[2])
                    except ValueError:
                        if same_uid:
                            return None
                        continue
                    proc_start_ticks: int | None = None
                    if len(fields) > 19:
                        try:
                            proc_start_ticks = int(fields[19])
                        except ValueError:
                            proc_start_ticks = None
                    children_by_ppid.setdefault(ppid, []).append(pid)
                    if self._pgid is not None and pgid == self._pgid:
                        survivors.add(pid)
                        continue
                    if marker_needle is not None and same_uid:
                        try:
                            env_bytes = (entry / "environ").read_bytes()
                        except (FileNotFoundError, ProcessLookupError):
                            continue
                        except PermissionError:
                            # On Linux (e.g. Ubuntu systemd (sd-pam) / ssh-agent with PR_SET_DUMPABLE=0),
                            # unrelated same-UID processes can legitimately deny /proc/<pid>/environ reads.
                            # Skip ONLY when kernel /proc/<pid>/stat proves the process started strictly before
                            # this run was spawned, OR Linux PR_SET_CHILD_SUBREAPER already verified ECHILD + CLEANUP_OK.
                            if (
                                proc_start_ticks is not None
                                and self._spawn_boot_ticks is not None
                                and proc_start_ticks < self._spawn_boot_ticks
                            ) or self._subreaper_cleanup_verified:
                                continue
                            return None
                        except OSError:
                            return None
                        if marker_needle in env_bytes:
                            survivors.add(pid)
                if not saw_self:
                    return None
                if isinstance(self.pid, int) and self.pid > 0:
                    stack = list(children_by_ppid.get(self.pid, []))
                    while stack:
                        cur = stack.pop()
                        if cur not in survivors:
                            survivors.add(cur)
                            stack.extend(children_by_ppid.get(cur, []))
                return survivors
            except Exception:
                return None
        try:
            # macOS/BSD ps: -A selects all processes, -E displays environment, -ww avoids column truncation!
            ps_proc = subprocess.run(
                ["ps", "-A", "-E", "-ww", "-o", "pid=,ppid=,pgid=,state=,command="],
                capture_output=True,
                text=True,
                timeout=4.0,
                check=False,
            )
            if ps_proc.returncode != 0:
                return None
            marker_str = f"CODEX_HUB_RUN_MARKER={self._run_marker}" if self._run_marker else None
            saw_self = False
            parsed_rows = 0
            for line in ps_proc.stdout.splitlines():
                parts = line.strip().split(None, 4)
                if len(parts) < 4 or not parts[0].isdigit() or not parts[1].isdigit() or not parts[2].isdigit():
                    continue
                parsed_rows += 1
                pid = int(parts[0])
                ppid = int(parts[1])
                pgid = int(parts[2])
                state = parts[3]
                cmd_tail = parts[4] if len(parts) > 4 else ""
                if pid == my_pid:
                    saw_self = True
                    continue
                if state.startswith("Z"):
                    continue
                children_by_ppid.setdefault(ppid, []).append(pid)
                if (self._pgid is not None and pgid == self._pgid) or (marker_str and marker_str in cmd_tail):
                    survivors.add(pid)
            # R7-P1-05: Reject empty, malformed, or incomplete ps output that didn't even observe our own PID!
            if parsed_rows == 0 or not saw_self:
                return None
            if isinstance(self.pid, int) and self.pid > 0:
                stack = list(children_by_ppid.get(self.pid, []))
                while stack:
                    cur = stack.pop()
                    if cur not in survivors:
                        survivors.add(cur)
                        stack.extend(children_by_ppid.get(cur, []))
            return survivors
        except Exception:
            return None

    @staticmethod
    def create_win_job() -> int | None:
        if os.name != "nt":
            return None
        try:
            hjob = _kernel32.CreateJobObjectW(None, None)
            if not hjob:
                return None
            info = _JobExtendedLimitInfo()
            info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            ok = _kernel32.SetInformationJobObject(hjob, 9, ctypes.byref(info), ctypes.sizeof(info))
            if not ok:
                _kernel32.CloseHandle(hjob)
                return None
            return int(hjob)
        except Exception:
            return None

    def _active_job_processes(self) -> int | None:
        if os.name != "nt":
            return None
        with self._lock:
            hjob = self._job_handle
            if not hjob or self._closed:
                return None
            acct = _JobBasicAccountingInfo()
            ok = _kernel32.QueryInformationJobObject(hjob, 1, ctypes.byref(acct), ctypes.sizeof(acct), None)
            if not ok:
                return None
            return int(acct.ActiveProcesses)

    def is_tree_dead(self) -> bool:
        """Return True ONLY when containment is verified AND immediate process + every descendant have exited."""
        if self._containment_failed:
            return False
        rc = self.proc.poll()
        if rc is None:
            return False
        # R8-P1-03, R10-P1-02 & R11-P1-02: Require BOTH normal wrapper exit (rc >= 0, rc != 125) AND exact
        # UTF-8 cleanup confirmation bytes written by _posix_subreaper.py; catch ALL read/decode errors fail-closed!
        if self._uses_containment_wrapper:
            if rc == 125 or rc < 0:
                self._containment_failed = True
                return False
            if self._containment_confirm_file is not None:
                try:
                    expected_bytes = f"CLEANUP_OK:{self._run_marker or ''}\n".encode("utf-8")
                    if (
                        not self._containment_confirm_file.is_file()
                        or self._containment_confirm_file.read_bytes() != expected_bytes
                    ):
                        self._containment_failed = True
                        return False
                    self._subreaper_cleanup_verified = True
                except Exception:
                    self._containment_failed = True
                    return False
        if os.name == "nt":
            with self._lock:
                has_job = bool(self._job_handle and not self._closed)
            if has_job:
                cnt = self._active_job_processes()
                return cnt == 0
            # Real Windows OS process without an attached Job handle MUST NOT fail open!
            if getattr(self.proc, "_handle", None) is not None and not self._closed:
                return False
            return True
        if self._pgid is not None:
            try:
                os.killpg(self._pgid, 0)
                return False
            except ProcessLookupError:
                pass
            except PermissionError:
                return False
            except OSError:
                return False
        survivors = self._find_posix_survivors()
        if survivors is None or len(survivors) > 0:
            return False
        if not self._sentinel_pipe_closed():
            return False
        return True

    def _wait_ready_before_terminate(self, timeout_sec: float = 1.5) -> None:
        """Wait briefly for Linux _posix_subreaper.py to enable PR_SET_CHILD_SUBREAPER & install SIGTERM handler."""
        if self._ready_r is None or self._ready_seen:
            return
        fd = self._ready_r
        try:
            if hasattr(select, "poll"):
                poller = select.poll()
                poller.register(fd, select.POLLIN | select.POLLHUP | select.POLLERR)
                if poller.poll(int(timeout_sec * 1000)):
                    os.read(fd, 1)
                    self._ready_seen = True
            elif sys.platform != "win32":
                ready, _, _ = select.select([fd], [], [], timeout_sec)
                if ready:
                    os.read(fd, 1)
                    self._ready_seen = True
            else:
                done = threading.Event()

                def _win_read() -> None:
                    try:
                        os.read(fd, 1)
                        self._ready_seen = True
                    except OSError:
                        pass
                    finally:
                        done.set()

                threading.Thread(target=_win_read, daemon=True).start()
                done.wait(timeout=timeout_sec)
        except (OSError, ValueError):
            pass

    def terminate_tree(self) -> bool:
        """Terminate immediate subprocess AND every descendant (incl. POSIX setsid escapees); return True ONLY when confirmed dead."""
        if self.is_tree_dead():
            return True
        if os.name == "nt":
            with self._lock:
                hjob = self._job_handle if not self._closed else None
            if hjob:
                try:
                    _kernel32.TerminateJobObject(hjob, 1)
                except Exception:
                    pass
            elif isinstance(self.pid, int) and self.pid > 0:
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(self.pid), "/T", "/F"],
                        capture_output=True,
                        timeout=5.0,
                        check=False,
                    )
                except Exception:
                    pass
        else:
            # R8-P1-03: When running inside our Linux subreaper or macOS kqueue wrapper, send SIGTERM to the wrapper
            # FIRST and allow `_POSIX_SUBREAPER_WAIT_SEC` (> wrapper's 3.0s cleanup timeout) so it cleanly reaps all
            # reparented/tracked descendants without premature wrapper SIGKILL!
            if self._uses_containment_wrapper and self.proc.poll() is None:
                self._wait_ready_before_terminate()
                try:
                    self.proc.terminate()
                    self.proc.wait(timeout=_POSIX_SUBREAPER_WAIT_SEC)
                except Exception:
                    pass
                if self.proc.poll() is None:
                    self._containment_failed = True
                    try:
                        self.proc.kill()
                        self.proc.wait(timeout=2.0)
                    except Exception:
                        pass
            if self._pgid is not None:
                try:
                    os.killpg(self._pgid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                except Exception:
                    pass
            for spid in (self._find_posix_survivors() or set()):
                try:
                    os.kill(spid, signal.SIGTERM)
                except Exception:
                    pass

        if self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=3.0)
            except Exception:
                pass
        if self.proc.poll() is None:
            if os.name != "nt":
                if self._pgid is not None:
                    try:
                        os.killpg(self._pgid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    except Exception:
                        pass
                for spid in (self._find_posix_survivors() or set()):
                    try:
                        os.kill(spid, signal.SIGKILL)
                    except Exception:
                        pass
            try:
                self.proc.kill()
                self.proc.wait(timeout=2.0)
            except Exception:
                pass
        elif os.name != "nt" and not self.is_tree_dead():
            if self._pgid is not None:
                try:
                    os.killpg(self._pgid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except Exception:
                    pass
            for spid in (self._find_posix_survivors() or set()):
                try:
                    os.kill(spid, signal.SIGKILL)
                except Exception:
                    pass

        if self._containment_failed:
            return False
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            if self.is_tree_dead():
                return True
            time.sleep(0.05)
        return self.is_tree_dead()

    def close(self) -> None:
        if os.name != "nt":
            if self._sentinel_r is not None:
                try:
                    os.close(self._sentinel_r)
                except Exception:
                    pass
                self._sentinel_r = None
            if self._ready_r is not None:
                try:
                    os.close(self._ready_r)
                except Exception:
                    pass
                self._ready_r = None
            return
        with self._lock:
            hjob = self._job_handle
            self._job_handle = None
            self._closed = True
        if hjob:
            try:
                _kernel32.CloseHandle(hjob)
            except Exception:
                pass
        close_proc = getattr(self.proc, "close_handle", None)
        if callable(close_proc):
            try:
                close_proc()
            except Exception:
                pass


class _SubscriberChannel:
    """R8-P1-11: Backpressure-safe SSE channel whose bounded log ring NEVER drops terminal `status` or `done` events."""

    def __init__(self, max_logs: int = 500) -> None:
        self._cond = threading.Condition()
        self._logs: deque[dict[str, Any]] = deque(maxlen=max_logs)
        self._status_ev: dict[str, Any] | None = None
        self._done_ev: dict[str, Any] | None = None
        self._done_delivered = False

    def publish(self, event: str, data: dict[str, Any]) -> None:
        with self._cond:
            if event == "log":
                self._logs.append(data)
            elif event == "status":
                self._status_ev = data
            elif event == "done":
                self._done_ev = data
            self._cond.notify_all()

    def get(self, timeout: float = 15.0) -> tuple[str, dict[str, Any]]:
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                if self._logs:
                    return "log", self._logs.popleft()
                if self._status_ev is not None:
                    st = self._status_ev
                    self._status_ev = None
                    return "status", st
                if self._done_ev is not None and not self._done_delivered:
                    self._done_delivered = True
                    return "done", self._done_ev
                rem = deadline - time.monotonic()
                if rem <= 0:
                    raise queue.Empty()
                self._cond.wait(timeout=rem)


class RunManager:
    """Thread-safe local Codex run manager with SSE log fan-out and workspace write locking."""

    def __init__(
        self,
        runs_dir: Path,
        *,
        allowed_roots: list[Path] | None = None,
        codex_cmd_override: list[str] | None = None,
    ) -> None:
        self.runs_dir = Path(runs_dir).resolve()
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.allowed_roots = allowed_roots
        self.codex_info = detect_codex_cli(codex_cmd_override)
        self._lock = threading.Lock()
        self._runs: dict[str, dict[str, Any]] = {}
        self._procs: dict[str, subprocess.Popen[Any]] = {}
        self._trees: dict[str, _ProcessTreeHandle] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._active_reservations: set[str] = set()
        self._cancelling: set[str] = set()
        self._logs: dict[str, list[str]] = {}
        self._subscribers: dict[str, list[_SubscriberChannel]] = {}
        self._corrupt_orphan_lock = False
        self._load_persisted_runs()

    @staticmethod
    def _reconcile_persisted_runtime(rdir: Path, meta: dict[str, Any]) -> bool:
        """R8-P1-04 & R9-P1-02: Reconcile any interrupted run persisted before server restart/crash.
        Returns True ONLY when the previously running process/tree is independently verified dead;
        NEVER assumes POSIX wrapper PID/PGID disappearance proves detached setsid() descendants exited,
        and preserves `containment_unresolved` across arbitrary subsequent restarts!
        """
        if meta.get("containment_unresolved"):
            return False
        rt_file = rdir / "runtime.json"
        if not rt_file.is_file():
            # An interrupted allow_write run without verifiable runtime metadata fails closed!
            return not bool(meta.get("allow_write"))
        try:
            rt = json.loads(rt_file.read_text(encoding="utf-8"))
        except Exception:
            return False
        if not isinstance(rt, dict):
            return False
        pid = rt.get("pid")
        pgid = rt.get("pgid")
        rt_platform = str(rt.get("platform") or "").strip().lower()
        is_writer = bool(meta.get("allow_write")) or bool(rt.get("allow_write"))
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
            return False

        # R9-P1-02: On POSIX, an interrupted writer's wrapper PID/PGID disappearing CANNOT establish that
        # detached setsid() descendants terminated; persist unresolved ownership fail-closed!
        if rt_platform != "nt" and is_writer:
            return False

        if os.name == "nt" and rt_platform == "nt":
            if is_writer and not bool(rt.get("win_job_contained")):
                return False
            try:
                _PROCESS_TERMINATE = 0x0001
                _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                _STILL_ACTIVE = 259
                hproc = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION | _PROCESS_TERMINATE, False, pid)
                if not hproc:
                    err = ctypes.get_last_error()
                    # ERROR_INVALID_PARAMETER (87) -> PID does not exist -> confirmed dead (Windows Job KILL_ON_JOB_CLOSE)!
                    if err == 87:
                        rt_file.unlink(missing_ok=True)
                        return True
                    return False
                try:
                    code = wintypes.DWORD(0)
                    if _kernel32.GetExitCodeProcess(hproc, ctypes.byref(code)) and code.value != _STILL_ACTIVE:
                        rt_file.unlink(missing_ok=True)
                        return True
                    return False
                finally:
                    _kernel32.CloseHandle(hproc)
            except Exception:
                return False

        if os.name == "nt":
            return False

        # POSIX read-only reconciliation: check process/group existence and fail closed if still alive or unverifiable!
        try:
            if isinstance(pgid, int) and not isinstance(pgid, bool) and pgid > 0:
                try:
                    os.killpg(pgid, 0)
                    return False
                except ProcessLookupError:
                    pass
                except PermissionError:
                    return False
            try:
                os.kill(pid, 0)
                return False
            except ProcessLookupError:
                rt_file.unlink(missing_ok=True)
                return True
            except PermissionError:
                return False
        except Exception:
            return False

    @staticmethod
    def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
        """R10-P1-01: Atomically write JSON via sibling temp file + fsync + os.replace."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        try:
            with tmp.open("w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
            raise

    def _load_persisted_runs(self) -> None:
        """R9-P1-02, R10-P1-01, R11-P1-01 & R12-P1-01: Independently enumerate ALL run directories
        indexed strictly by unique directory name, quarantine mismatched/duplicate metadata IDs,
        and preserve every unresolved writer workspace reservation across arbitrary restarts.
        """
        seen_raw_ids: dict[str, str] = {}
        for rdir in sorted(self.runs_dir.iterdir()):
            if not rdir.is_dir():
                continue
            dir_id = rdir.name
            meta_file = rdir / "meta.json"
            rt_file = rdir / "runtime.json"
            has_meta = meta_file.is_file()
            has_rt = rt_file.is_file()
            if not has_meta and not has_rt:
                continue

            meta: dict[str, Any] | None = None
            meta_corrupt = False
            if has_meta:
                try:
                    parsed_m = json.loads(meta_file.read_text(encoding="utf-8"))
                    if isinstance(parsed_m, dict) and parsed_m.get("id") and parsed_m.get("workspace"):
                        meta = parsed_m
                    else:
                        meta_corrupt = True
                except Exception:
                    meta_corrupt = True

            rt: dict[str, Any] | None = None
            rt_corrupt = False
            if has_rt:
                try:
                    parsed_r = json.loads(rt_file.read_text(encoding="utf-8"))
                    if isinstance(parsed_r, dict):
                        rt = parsed_r
                    else:
                        rt_corrupt = True
                except Exception:
                    rt_corrupt = True

            if meta is None:
                # Missing, empty, or truncated meta.json!
                if has_rt:
                    if rt is not None and isinstance(rt.get("workspace"), str) and rt["workspace"].strip():
                        ws_str = rt["workspace"].strip()
                        rid = dir_id
                        is_writer = bool(rt.get("allow_write", True))
                        reconstructed: dict[str, Any] = {
                            "id": rid,
                            "mode": "track_dev" if is_writer else "final_gate",
                            "workspace": ws_str,
                            "workspace_key": ws_str.lower() if os.name == "nt" else ws_str,
                            "model": "unknown",
                            "effort": "high",
                            "allow_write": is_writer,
                            "bundled_files": 0,
                            "bundled_bytes": 0,
                            "screenshots": [],
                            "status": "failed",
                            "exit_code": None,
                            "verdict": None if is_writer else "INVALID",
                            "p0_count": None,
                            "p1_count": None,
                            "containment_unresolved": True,
                            "error": "Corrupt or missing run metadata alongside active runtime record; workspace remains locked.",
                            "created_at": utc_now_iso(),
                            "finished_at": utc_now_iso(),
                        }
                        self._active_reservations.add(rid)
                        self._runs[rid] = reconstructed
                        try:
                            self._save_meta(reconstructed, run_dir=rdir)
                        except Exception:
                            pass
                    else:
                        # Both meta.json and runtime.json lack trustworthy workspace identity -> fail closed globally!
                        self._corrupt_orphan_lock = True
                elif meta_corrupt:
                    self._corrupt_orphan_lock = True
                continue

            raw_meta_id = str(meta["id"]).strip()
            unresolved = bool(meta.get("containment_unresolved"))
            rt_inconsistent = False

            # R12-P1-01: Validate directory-to-metadata identity and detect duplicate metadata IDs before indexing or saving!
            id_mismatch = raw_meta_id != dir_id
            dup_raw_id = raw_meta_id in seen_raw_ids
            seen_raw_ids.setdefault(raw_meta_id, dir_id)
            if id_mismatch or dup_raw_id:
                rt_inconsistent = True
                meta["id"] = dir_id
            if dup_raw_id:
                prev_dir_id = seen_raw_ids[raw_meta_id]
                prev_meta = self._runs.get(prev_dir_id)
                if prev_meta is not None:
                    prev_meta["status"] = "failed"
                    prev_meta["containment_unresolved"] = True
                    prev_meta["error"] = "Duplicate persisted run ID detected across run directories; workspace remains locked."
                    if prev_meta.get("mode") == "final_gate":
                        prev_meta["verdict"] = "INVALID"
                    prev_meta["finished_at"] = prev_meta.get("finished_at") or utc_now_iso()
                    self._active_reservations.add(prev_dir_id)
                    try:
                        self._save_meta(prev_meta, run_dir=self.runs_dir / prev_dir_id)
                    except Exception:
                        pass

            rid = dir_id
            extra_locked: list[str] = [
                str(p).strip()
                for p in (meta.get("extra_locked_workspaces") or [])
                if isinstance(p, str) and str(p).strip()
            ]
            if has_rt:
                if rt_corrupt or rt is None:
                    rt_inconsistent = True
                else:
                    if rt.get("allow_write") and not meta.get("allow_write"):
                        meta["allow_write"] = True
                        rt_inconsistent = True
                    rt_ws = str(rt.get("workspace") or "").strip()
                    if rt_ws:
                        try:
                            rt_ws_res = Path(rt_ws).resolve()
                            meta_ws_res = Path(str(meta["workspace"])).resolve()
                            if rt_ws_res != meta_ws_res:
                                # R11-P1-01: Quarantine BOTH meta.json workspace AND conflicting runtime.json workspace!
                                rt_inconsistent = True
                                rt_ws_str = str(rt_ws_res)
                                if rt_ws_str not in extra_locked:
                                    extra_locked.append(rt_ws_str)
                        except Exception:
                            rt_inconsistent = True
                            self._corrupt_orphan_lock = True
            if extra_locked:
                meta["extra_locked_workspaces"] = extra_locked

            if meta.get("status") == "running" or has_rt or unresolved or rt_inconsistent:
                confirmed_dead = (not rt_inconsistent) and self._reconcile_persisted_runtime(rdir, meta)
                meta["status"] = "failed"
                if confirmed_dead:
                    meta["containment_unresolved"] = False
                    meta["error"] = "Interrupted by server restart (process verified terminated)."
                else:
                    meta["containment_unresolved"] = True
                    meta["error"] = (
                        "Duplicate or mismatched run directory identity detected; workspace remains locked."
                        if (id_mismatch or dup_raw_id)
                        else "Interrupted by server restart; surviving process not confirmed dead; workspace remains locked."
                    )
                    self._active_reservations.add(rid)
                if meta.get("mode") == "final_gate":
                    meta["verdict"] = "INVALID"
                meta["finished_at"] = meta.get("finished_at") or utc_now_iso()
                try:
                    self._save_meta(meta, run_dir=rdir)
                except Exception:
                    pass
            self._runs[rid] = meta

    def _save_meta(self, run: dict[str, Any], *, run_dir: Path | None = None) -> None:
        rdir = run_dir if run_dir is not None else (self.runs_dir / run["id"])
        self._atomic_write_json(rdir / "meta.json", run)

    def _save_runtime(self, run_id: str, info: dict[str, Any]) -> None:
        rdir = self.runs_dir / run_id
        self._atomic_write_json(rdir / "runtime.json", info)

    def _clear_runtime(self, run_id: str) -> None:
        for fname in ("runtime.json", "subreaper_ok.flag"):
            try:
                (self.runs_dir / run_id / fname).unlink(missing_ok=True)
            except Exception:
                pass

    def _publish(self, run_id: str, event: str, data: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers.get(run_id) or [])
        for ch in subs:
            ch.publish(event, data)

    def get_run_snapshot(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            run = self._runs.get(run_id)
            return dict(run) if run is not None else None

    def shutdown(self, timeout_sec: float = 10.0) -> bool:
        """R8-P1-04: Managed server shutdown terminating & draining all active runs before process exit."""
        with self._lock:
            active_ids = list(self._active_reservations)
        for rid in active_ids:
            try:
                self.cancel_run(rid)
            except Exception:
                pass
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            with self._lock:
                threads = [t for t in self._threads.values() if t.is_alive()]
            if not threads:
                break
            for t in threads:
                t.join(timeout=min(0.5, max(0.05, deadline - time.monotonic())))
        with self._lock:
            return len(self._active_reservations) == 0

    def list_runs(self) -> list[dict[str, Any]]:
        # R13-P1-02: Return independent snapshots while holding self._lock so concurrent finalization can never mutate issued history objects!
        with self._lock:
            items = [dict(r) for r in self._runs.values()]
        items.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        return items[:50]

    def get_run_detail(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            run = dict(self._runs[run_id]) if run_id in self._runs else None
            mem_logs = list(self._logs.get(run_id) or [])
        if run is None:
            return None
        rdir = self.runs_dir / run_id
        report_md = ""
        report_file = rdir / "report.md"
        if report_file.is_file():
            report_md = report_file.read_text(encoding="utf-8", errors="replace")
        if not mem_logs:
            log_file = rdir / "run.log"
            if log_file.is_file():
                mem_logs = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-400:]
        return {"run": run, "report_markdown": report_md, "log_tail": mem_logs[-400:]}

    def subscribe(self, run_id: str) -> tuple[list[str], dict[str, Any], _SubscriberChannel] | None:
        with self._lock:
            if run_id not in self._runs:
                return None
            run_copy = dict(self._runs[run_id])
            backlog = list(self._logs.get(run_id) or [])
            ch = _SubscriberChannel(max_logs=500)
            if run_copy["status"] == "running":
                self._subscribers.setdefault(run_id, []).append(ch)
            return backlog, run_copy, ch

    def unsubscribe(self, run_id: str, ch: _SubscriberChannel) -> None:
        with self._lock:
            subs = self._subscribers.get(run_id)
            if subs and ch in subs:
                subs.remove(ch)

    def start_run(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.codex_info["found"]:
            raise HubRunError(503, "CODEX_NOT_FOUND", "Local codex CLI binary was not found.")

        mode = str(payload.get("mode") or "final_gate").strip()
        if mode not in ("blind_review", "track_dev", "final_gate"):
            raise HubRunError(422, "INVALID_MODE", "mode must be blind_review, track_dev, or final_gate.")

        try:
            ws = validate_workspace(str(payload.get("workspace") or ""), self.allowed_roots)
        except ValueError as exc:
            raise HubRunError(422, "INVALID_WORKSPACE", str(exc)) from exc

        try:
            raw_shots = payload.get("screenshot_paths")
            if raw_shots is not None and not isinstance(raw_shots, list):
                raise ValueError("screenshot_paths must be a list of file paths.")
            screenshots = validate_screenshots(raw_shots or [], ws)
        except ValueError as exc:
            raise HubRunError(422, "INVALID_SCREENSHOT", str(exc)) from exc

        model = str(payload.get("model") or "gpt-6.3-astra").strip()[:80]
        if not model or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]*", model):
            raise HubRunError(422, "INVALID_MODEL", "Invalid model identifier.")

        effort = str(payload.get("effort") or ("xhigh" if mode == "final_gate" else "high")).strip()
        if effort not in ("low", "medium", "high", "xhigh"):
            raise HubRunError(422, "INVALID_EFFORT", "effort must be low, medium, high, or xhigh.")

        prompt = normalize_prompt_text(str(payload.get("prompt") or ""))
        if not prompt:
            raise HubRunError(422, "INVALID_PROMPT", "prompt cannot be empty.")

        raw_allow_write = payload.get("allow_write", False)
        if not isinstance(raw_allow_write, bool):
            raise HubRunError(422, "INVALID_REQUEST", "allow_write must be a JSON boolean.")
        allow_write = raw_allow_write and mode == "track_dev"
        if allow_write and not _host_supports_write_containment():
            raise HubRunError(
                501,
                "CONTAINMENT_UNSUPPORTED",
                "Write-enabled track_dev runs require kernel process-tree containment (Windows Job Objects or Linux PR_SET_CHILD_SUBREAPER); use read-only mode or standalone scripts/dispatch-codex.sh on macOS/BSD.",
            )
        raw_globs = payload.get("include_globs") if "include_globs" in payload else payload.get("bundle_globs")
        if raw_globs is not None and (not isinstance(raw_globs, list) or not all(isinstance(g, str) for g in raw_globs)):
            raise HubRunError(422, "INVALID_REQUEST", "include_globs must be a list of glob strings.")
        raw_excludes = payload.get("exclude_dirs")
        if raw_excludes is not None and (not isinstance(raw_excludes, list) or not all(isinstance(e, str) for e in raw_excludes)):
            raise HubRunError(422, "INVALID_REQUEST", "exclude_dirs must be a list of directory names.")
        raw_max_bytes = payload.get("max_bytes")
        if raw_max_bytes is not None:
            if isinstance(raw_max_bytes, bool):
                raise HubRunError(422, "INVALID_REQUEST", "max_bytes must be a positive integer.")
            try:
                max_bytes = int(raw_max_bytes)
            except (TypeError, ValueError) as exc:
                raise HubRunError(422, "INVALID_REQUEST", "max_bytes must be a positive integer.") from exc
            if max_bytes < 100:
                raise HubRunError(422, "INVALID_REQUEST", "max_bytes must be at least 100.")
        else:
            max_bytes = DEFAULT_MAX_BUNDLE_BYTES

        include_globs = raw_globs or []
        exclude_dirs = raw_excludes or []

        def _paths_overlap(a: Path, b: Path) -> bool:
            if a == b:
                return True
            try:
                a.relative_to(b)
                return True
            except ValueError:
                pass
            try:
                b.relative_to(a)
                return True
            except ValueError:
                return False

        ws_key = str(ws).lower() if os.name == "nt" else str(ws)
        run_id = f"run_{uuid.uuid4().hex[:10]}"
        run_record: dict[str, Any] = {
            "id": run_id,
            "mode": mode,
            "workspace": str(ws),
            "workspace_key": ws_key,
            "model": model,
            "effort": effort,
            "allow_write": allow_write,
            "bundled_files": 0,
            "bundled_bytes": 0,
            "screenshots": [str(s) for s in screenshots],
            "status": "running",
            "exit_code": None,
            "verdict": None,
            "p0_count": None,
            "p1_count": None,
            "error": None,
            "created_at": utc_now_iso(),
            "finished_at": None,
        }

        # P1-05 & R10-P1-01: Reserve workspace slot atomically BEFORE collecting any source bundle!
        with self._lock:
            if self._corrupt_orphan_lock:
                raise HubRunError(
                    409,
                    "WORKSPACE_BUSY",
                    "Unrecoverable corrupt run metadata detected in runs directory; inspect and clear runs directory before starting new runs.",
                )
            active_runs = [
                r for rid, r in self._runs.items()
                if rid in self._active_reservations
            ]
            for ar in active_runs:
                locked_paths = [ar["workspace"], *(ar.get("extra_locked_workspaces") or [])]
                for lp in locked_paths:
                    try:
                        ar_ws = Path(lp).resolve()
                    except Exception:
                        raise HubRunError(
                            409,
                            "WORKSPACE_BUSY",
                            "Quarantined run holds unresolvable workspace lock.",
                        )
                    if _paths_overlap(ar_ws, ws) and (ar["allow_write"] or allow_write or ar.get("containment_unresolved")):
                        raise HubRunError(
                            409,
                            "WORKSPACE_BUSY",
                            "Another active run holds write access or overlaps a write run on this workspace.",
                        )
            if len(active_runs) >= MAX_CONCURRENT_RUNS:
                raise HubRunError(429, "TOO_MANY_RUNS", f"Maximum {MAX_CONCURRENT_RUNS} concurrent runs reached.")
            self._active_reservations.add(run_id)
            self._runs[run_id] = run_record
            self._logs[run_id] = []

        try:
            stdin_text = prompt
            if mode == "final_gate" and screenshots and "VISUAL_GATE" not in stdin_text:
                stdin_text += (
                    "\n\n[Visual Evidence Gate Requirement] Inspect EVERY attached screenshot (-i) and confirm "
                    "visual verification with an explicit line: VISUAL_GATE: PASS (or VISUAL_GATE: FAIL)."
                )
            bundled_count = 0
            bundled_bytes = 0
            # Enforce bundle-preview parity: final_gate ALWAYS bundles (default **/* when globs empty) and fails closed!
            should_bundle = (mode == "final_gate") or (mode == "blind_review" and bool(include_globs))
            if should_bundle:
                bundle = build_source_bundle(ws, include_globs=include_globs, exclude_dirs=exclude_dirs, max_bytes=max_bytes)
                if mode == "final_gate" and bundle["unreadable_files"]:
                    raise HubRunError(
                        422,
                        "INCOMPLETE_BUNDLE",
                        f"Final Gate could not read matched files: {', '.join(bundle['unreadable_files'][:5])}",
                    )
                if mode == "final_gate" and bundle["truncated"]:
                    raise HubRunError(
                        413,
                        "BUNDLE_TOO_LARGE",
                        f"Final Gate source bundle exceeded {max_bytes} bytes; narrow include_globs before launching.",
                    )
                if mode == "final_gate" and bundle["file_count"] == 0:
                    raise HubRunError(
                        422,
                        "EMPTY_BUNDLE",
                        "Final Gate source bundle matched 0 readable files; check include_globs.",
                    )
                bundled_count = bundle["file_count"]
                bundled_bytes = bundle["total_bytes"]
                # R6-P1-06: Preserve any appended visual-review gate requirement on stdin_text!
                stdin_text = stdin_text + "\n" + bundle["content"]

            rdir = self.runs_dir / run_id
            rdir.mkdir(parents=True, exist_ok=True)
            report_path = rdir / "report.md"

            argv = list(self.codex_info["cmd"]) + [
                "exec",
                "--skip-git-repo-check",
                "-C",
                str(ws),
                "-m",
                model,
            ]
            caps = self.codex_info["capabilities"]
            if caps.get("supports_effort", True):
                argv += ["--effort", effort]
            else:
                argv += ["-c", f"model_reasoning_effort={effort}"]

            if allow_write:
                if caps.get("supports_approve_for_me", True):
                    argv.append("--approve-for-me")
                else:
                    argv.append("--full-auto")
            else:
                argv += ["-s", "read-only"]
                if caps.get("supports_no_subagents", True):
                    argv.append("--no-subagents")

            for img in screenshots:
                argv += ["-i", str(img)]
            argv += ["-o", str(report_path), "-"]

            worker = threading.Thread(
                target=self._execute_subprocess,
                args=(run_id, argv, ws, stdin_text, report_path),
                daemon=True,
            )
            with self._lock:
                run_record["bundled_files"] = bundled_count
                run_record["bundled_bytes"] = bundled_bytes
                self._threads[run_id] = worker
                self._save_meta(run_record)
                snap = dict(run_record)
            worker.start()
            return snap
        except Exception:
            with self._lock:
                self._active_reservations.discard(run_id)
                self._runs.pop(run_id, None)
                self._logs.pop(run_id, None)
                self._threads.pop(run_id, None)
                self._cancelling.discard(run_id)
            raise

    @staticmethod
    def _terminate_and_confirm(proc: subprocess.Popen[Any], tree: _ProcessTreeHandle | None = None) -> bool:
        """Terminate subprocess tree and return True ONLY when immediate process and descendants are confirmed dead."""
        if tree is not None:
            return tree.terminate_tree()
        if proc.poll() is not None:
            return True
        try:
            proc.terminate()
            proc.wait(timeout=3.0)
            if proc.poll() is not None:
                return True
        except Exception:
            pass
        try:
            proc.kill()
            proc.wait(timeout=2.0)
        except Exception:
            pass
        return proc.poll() is not None

    def _execute_subprocess(
        self,
        run_id: str,
        argv: list[str],
        ws: Path,
        stdin_text: str,
        report_path: Path,
    ) -> None:
        log_file = self.runs_dir / run_id / "run.log"
        proc: subprocess.Popen[bytes] | None = None
        tree: _ProcessTreeHandle | None = None
        # R12-P1-02: Compute local outcome without mutating self._runs[run_id] until final containment verification completes,
        # ensuring SSE subscribers and GET snapshots NEVER observe a provisional PASS before downgrade!
        outcome: dict[str, Any] = {}
        try:
            with self._lock:
                if self._runs[run_id]["status"] == "cancelled" or run_id in self._cancelling:
                    outcome = {"status": "cancelled"}
                    return

            if not argv or not Path(argv[0]).is_absolute():
                raise RuntimeError(f"Refusing to launch non-absolute Codex executable inside audited workspace: {argv[0] if argv else ''!r}")

            # P1-03 & P1-04: Pre-execution Windows Job Object containment (CREATE_SUSPENDED -> Assign -> Resume)
            # + POSIX new session + binary pipes (exact UTF-8 LF bytes without CRLF expansion)!
            win_job = _ProcessTreeHandle.create_win_job() if os.name == "nt" else None
            win_job_contained = False
            if os.name == "nt" and subprocess.Popen is _REAL_POPEN:
                if not win_job:
                    raise RuntimeError("Failed to create Windows Job Object for process-tree containment.")
                try:
                    proc = _WinJobProcess(argv, ws, win_job)
                except Exception:
                    try:
                        _kernel32.CloseHandle(win_job)
                    except Exception:
                        pass
                    raise
                tree = _ProcessTreeHandle(proc, job_handle=win_job, preassigned=True)
                win_job_contained = True
            else:
                popen_kwargs: dict[str, Any] = {
                    "cwd": str(ws),
                    "stdin": subprocess.PIPE,
                    "stdout": subprocess.PIPE,
                    "stderr": subprocess.STDOUT,
                    "shell": False,
                }
                posix_marker: str | None = None
                sent_r: int | None = None
                sent_w: int | None = None
                ready_r: int | None = None
                ready_w: int | None = None
                confirm_flag: Path | None = None
                spawn_boot_ticks: int | None = None
                launch_argv = list(argv)
                uses_containment_wrapper = False
                if os.name != "nt":
                    spawn_boot_ticks = _current_linux_boot_ticks()
                    posix_marker = f"{run_id}_{uuid.uuid4().hex[:8]}"
                    sent_r, sent_w = os.pipe()
                    pass_fd_list = [sent_w]
                    popen_kwargs["start_new_session"] = True
                    popen_kwargs["env"] = {
                        **os.environ,
                        "CODEX_HUB_RUN_MARKER": posix_marker,
                    }
                    # R8-P0-01, R8-P1-03 & R10-P1-02: Launch trusted POSIX containment wrapper via isolated `-I` + absolute path
                    # with positive cleanup confirmation flag and startup ready handshake FD!
                    if subprocess.Popen is _REAL_POPEN:
                        confirm_flag = self.runs_dir / run_id / "subreaper_ok.flag"
                        if sys.platform.lower().startswith("linux"):
                            ready_r, ready_w = os.pipe()
                            pass_fd_list.append(ready_w)
                        launch_argv, uses_containment_wrapper = _build_posix_containment_argv(
                            argv,
                            posix_marker=posix_marker,
                            confirm_file=confirm_flag,
                            ready_fd=ready_w,
                        )
                    popen_kwargs["pass_fds"] = tuple(pass_fd_list)
                try:
                    proc = subprocess.Popen(launch_argv, **popen_kwargs)
                except Exception:
                    if sent_r is not None:
                        os.close(sent_r)
                    if sent_w is not None:
                        os.close(sent_w)
                    if ready_r is not None:
                        os.close(ready_r)
                    if ready_w is not None:
                        os.close(ready_w)
                    if win_job:
                        try:
                            _kernel32.CloseHandle(win_job)
                        except Exception:
                            pass
                    raise
                if sent_w is not None:
                    os.close(sent_w)
                if ready_w is not None:
                    os.close(ready_w)
                tree = _ProcessTreeHandle(
                    proc,
                    job_handle=win_job,
                    preassigned=False,
                    run_marker=posix_marker,
                    sentinel_r=sent_r,
                    uses_containment_wrapper=uses_containment_wrapper,
                    containment_confirm_file=confirm_flag if uses_containment_wrapper else None,
                    ready_r=ready_r if uses_containment_wrapper else None,
                    spawn_boot_ticks=spawn_boot_ticks,
                )

            self._save_runtime(
                run_id,
                {
                    "pid": getattr(proc, "pid", None),
                    "pgid": tree._pgid,
                    "run_marker": tree._run_marker,
                    "workspace": str(ws),
                    "allow_write": bool(self._runs.get(run_id, {}).get("allow_write")),
                    "platform": os.name,
                    "win_job_contained": win_job_contained,
                },
            )

            cancelled_during_spawn = False
            with self._lock:
                if self._runs[run_id]["status"] == "cancelled" or run_id in self._cancelling:
                    cancelled_during_spawn = True
                else:
                    self._procs[run_id] = proc
                    self._trees[run_id] = tree
            if cancelled_during_spawn:
                self._terminate_and_confirm(proc, tree)
                outcome = {"status": "cancelled"}
                return

            stdin_bytes = stdin_text.encode("utf-8")
            stdin_state: dict[str, Any] = {"done": False, "error": None}

            # P1-04: Propagate every stdin write/flush/close failure so partial source delivery can NEVER authorize PASS!
            def _feed_stdin() -> None:
                pipe = proc.stdin if proc is not None else None
                if pipe is None:
                    stdin_state["error"] = "Subprocess stdin pipe is unavailable."
                    return
                try:
                    view = memoryview(stdin_bytes)
                    while view:
                        written = pipe.write(view)
                        if written is None:
                            break
                        if written <= 0:
                            raise OSError("Zero-byte write to subprocess stdin.")
                        view = view[written:]
                    pipe.flush()
                    pipe.close()
                    stdin_state["done"] = True
                except Exception as exc:
                    stdin_state["error"] = f"{type(exc).__name__}: {exc}"
                    try:
                        pipe.close()
                    except Exception:
                        pass

            # P1-02, R6-P1-08, R7-P1-09/10 & R8-P1-07/08: Drain stdout concurrently with strict UTF-8 / NUL
            # decoding checks, confirmed-echo filtering, and monotonic attachment-error status!
            stdout_state: dict[str, Any] = {
                "done": False,
                "error": None,
                "decode_error": None,
                "has_attachment_error": False,
            }
            echo_filter = _StdinEchoFilter(stdin_text)

            def _drain_stdout() -> None:
                if proc is None or proc.stdout is None:
                    stdout_state["error"] = "Subprocess stdout pipe is unavailable."
                    return
                try:
                    # R9-P1-05, R10-P1-04, R10-P1-06 & R11-P1-04: Explicit 3-byte UTF-8 BOM prefix handling feeding strict
                    # UTF-8 incremental decoder (rejecting truncated EF / EF BB prefixes identically to decode_raw_cli_log_bytes!),
                    # single-read `read1()` for real-time SSE delivery, and strict O(N) framing!
                    utf8_dec = codecs.getincrementaldecoder("utf-8")(errors="strict")
                    bom_buf = bytearray()
                    bom_resolved = False
                    framer = _IncrementalLineFramer()

                    def _decode_stream_bytes(raw_chunk: bytes) -> str:
                        nonlocal utf8_dec, bom_resolved
                        if not raw_chunk:
                            return ""
                        if b"\x00" in raw_chunk:
                            stdout_state["decode_error"] = "Captured CLI output contained unexpected NUL bytes."
                            raw_chunk = raw_chunk.replace(b"\x00", b"")
                            if not raw_chunk:
                                return ""
                        feed_bytes = raw_chunk
                        if not bom_resolved:
                            bom_buf.extend(raw_chunk)
                            if len(bom_buf) < 3 and b"\xef\xbb\xbf".startswith(bytes(bom_buf)):
                                return ""
                            bom_resolved = True
                            if bytes(bom_buf[:3]) == b"\xef\xbb\xbf":
                                feed_bytes = bytes(bom_buf[3:])
                            else:
                                feed_bytes = bytes(bom_buf)
                            bom_buf.clear()
                        if not feed_bytes:
                            return ""
                        try:
                            return utf8_dec.decode(feed_bytes, final=False)
                        except UnicodeDecodeError:
                            stdout_state["decode_error"] = "Captured CLI output contained invalid UTF-8 bytes."
                            utf8_dec = codecs.getincrementaldecoder("utf-8")(errors="replace")
                            return utf8_dec.decode(feed_bytes, final=False)

                    def _finalize_stream_bytes() -> str:
                        nonlocal bom_resolved
                        pending = b""
                        if not bom_resolved and bom_buf:
                            bom_resolved = True
                            pending = bytes(bom_buf)
                            bom_buf.clear()
                        try:
                            out_tail = utf8_dec.decode(pending, final=True)
                            rem_state = utf8_dec.getstate()
                            if rem_state and rem_state[0]:
                                stdout_state["decode_error"] = "Captured CLI output ended with undecoded UTF-8 bytes."
                            return out_tail
                        except UnicodeDecodeError:
                            stdout_state["decode_error"] = "Captured CLI output ended with truncated UTF-8 bytes."
                            return ""

                    def _emit_line(line: str, fh_out: Any) -> None:
                        if echo_filter.feed_line_and_check_attach_error(line):
                            stdout_state["has_attachment_error"] = True
                        fh_out.write(line + "\n")
                        fh_out.flush()
                        with self._lock:
                            buf = self._logs.setdefault(run_id, [])
                            buf.append(line)
                            if len(buf) > 2000:
                                del buf[:500]
                        self._publish(run_id, "log", {"line": line})

                    with log_file.open("w", encoding="utf-8", newline="\n") as fh:
                        read_fn = getattr(proc.stdout, "read1", None) or getattr(proc.stdout, "read", None)
                        if callable(read_fn):
                            while True:
                                chunk = read_fn(4096)
                                if not chunk:
                                    break
                                if isinstance(chunk, (bytes, bytearray)):
                                    piece = _decode_stream_bytes(bytes(chunk))
                                else:
                                    piece = str(chunk)
                                    if "\x00" in piece:
                                        stdout_state["decode_error"] = "Captured CLI output contained unexpected NUL characters."
                                        piece = piece.replace("\x00", "")
                                for ln in framer.feed(piece):
                                    _emit_line(ln, fh)
                            tail_piece = _finalize_stream_bytes()
                            for ln in framer.feed(tail_piece):
                                _emit_line(ln, fh)
                            for ln in framer.flush():
                                _emit_line(ln, fh)
                        else:
                            for raw_line in proc.stdout:
                                if isinstance(raw_line, (bytes, bytearray)):
                                    decoded = _decode_stream_bytes(bytes(raw_line))
                                else:
                                    decoded = str(raw_line)
                                    if "\x00" in decoded:
                                        stdout_state["decode_error"] = "Captured CLI output contained unexpected NUL characters."
                                        decoded = decoded.replace("\x00", "")
                                for ln in framer.feed(decoded):
                                    _emit_line(ln, fh)
                            tail_piece = _finalize_stream_bytes()
                            for ln in framer.feed(tail_piece):
                                _emit_line(ln, fh)
                            for ln in framer.flush():
                                _emit_line(ln, fh)
                    if echo_filter.finalize_has_unconfirmed_error():
                        stdout_state["has_attachment_error"] = True
                    stdout_state["done"] = True
                except Exception as exc:
                    stdout_state["error"] = f"{type(exc).__name__}: {exc}"
                finally:
                    try:
                        proc.stdout.close()
                    except Exception:
                        pass

            feeder = threading.Thread(target=_feed_stdin, daemon=True)
            drainer = threading.Thread(target=_drain_stdout, daemon=True)
            feeder.start()
            drainer.start()

            # Supervise launcher exit directly instead of blocking on stdout EOF!
            exit_code = proc.wait()

            # P1-02 & P1-05: Immediately terminate any surviving descendant processes holding inherited handles or mutating workspace!
            tree_dead_now = tree.is_tree_dead()
            if not tree_dead_now:
                tree_dead_now = tree.terminate_tree()

            drainer.join(timeout=5.0)
            feeder.join(timeout=5.0)
            stdin_delivered = bool(stdin_state["done"] and stdin_state["error"] is None and not feeder.is_alive())
            stdout_complete = bool(stdout_state["done"] and stdout_state["error"] is None and not drainer.is_alive())
            if not stdin_delivered and not tree_dead_now:
                tree_dead_now = tree.terminate_tree()

            report_md = ""
            report_decode_error: str | None = None
            if report_path.is_file():
                try:
                    report_md = read_text_strict(report_path.read_bytes(), label="report.md", allow_bomless_utf16=True)
                except (OSError, UnicodeError, ValueError) as exc:
                    report_decode_error = f"Authoritative report could not be decoded cleanly: {exc}"
            with self._lock:
                run_ro = self._runs[run_id]
                run_mode = run_ro["mode"]
                run_shots = list(run_ro.get("screenshots") or [])
                was_cancelled = (run_ro["status"] == "cancelled") or (run_id in self._cancelling)
                existing_err = run_ro.get("error")

            if was_cancelled:
                outcome = {"status": "cancelled"}
            elif not tree_dead_now:
                # P1-03 & R11-P1-02: NEVER attach completed/PASS when process-tree termination is unconfirmed!
                outcome = {
                    "exit_code": exit_code,
                    "status": "failed",
                    "verdict": "INVALID" if run_mode == "final_gate" else None,
                    "p0_count": None,
                    "p1_count": None,
                    "containment_unresolved": True,
                    "error": "Subprocess tree termination not yet confirmed; workspace remains locked.",
                }
            elif not stdin_delivered:
                outcome = {
                    "exit_code": exit_code,
                    "status": "failed",
                    "verdict": "INVALID" if run_mode == "final_gate" else None,
                    "p0_count": None,
                    "p1_count": None,
                    "error": f"Incomplete stdin delivery: {stdin_state['error'] or 'stdin feeder timed out'}",
                }
            elif not stdout_complete:
                outcome = {
                    "exit_code": exit_code,
                    "status": "failed",
                    "verdict": "INVALID" if run_mode == "final_gate" else None,
                    "p0_count": None,
                    "p1_count": None,
                    "error": f"Incomplete stdout/log capture: {stdout_state['error'] or 'stdout drainer timed out'}",
                }
            elif run_mode == "final_gate" and (report_decode_error or stdout_state["decode_error"]):
                # R8-P1-08: Fail closed on ambiguous/undecodable report or CLI stdout/stderr bytes!
                outcome = {
                    "exit_code": exit_code,
                    "status": "failed",
                    "verdict": "INVALID",
                    "p0_count": None,
                    "p1_count": None,
                    "error": report_decode_error or stdout_state["decode_error"],
                }
            else:
                if run_mode == "final_gate":
                    parsed = parse_gate_report(
                        report_md,
                        "final_gate",
                        expected_screenshots=run_shots,
                        has_attachment_error=bool(stdout_state["has_attachment_error"]),
                    )
                    verdict_val = parsed["verdict"] if exit_code == 0 else "INVALID"
                    p0_val = parsed["p0_count"]
                    p1_val = parsed["p1_count"]
                else:
                    verdict_val = None
                    p0_val = None
                    p1_val = None
                outcome = {
                    "exit_code": exit_code,
                    "status": "completed" if exit_code == 0 else "failed",
                    "verdict": verdict_val,
                    "p0_count": p0_val,
                    "p1_count": p1_val,
                    "error": (f"Process exited with code {exit_code}" if exit_code != 0 and not existing_err else existing_err),
                }
        except Exception as exc:
            if proc is not None:
                self._terminate_and_confirm(proc, tree)
            with self._lock:
                run_ro = self._runs[run_id]
                is_canc = (run_ro["status"] == "cancelled") or (run_id in self._cancelling)
                run_mode = run_ro["mode"]
            if is_canc:
                outcome = {"status": "cancelled"}
            else:
                outcome = {
                    "status": "failed",
                    "verdict": "INVALID" if run_mode == "final_gate" else None,
                    "p0_count": None,
                    "p1_count": None,
                    "error": str(exc),
                }
        finally:
            # P1-05, P1-03, R11-P1-02 & R12-P1-02: Complete final containment verification BEFORE committing
            # ANY terminal metadata to self._runs[run_id], then commit and publish ONCE atomically!
            try:
                confirmed_dead = (tree is None) or tree.is_tree_dead()
                if not confirmed_dead and tree is not None:
                    confirmed_dead = tree.terminate_tree()
            except Exception:
                confirmed_dead = False

            snap: dict[str, Any] | None = None
            finished_ts = utc_now_iso()
            with self._lock:
                run = self._runs[run_id]
                final_patch = dict(outcome)
                if (run["status"] == "cancelled" or run_id in self._cancelling) and final_patch.get("status") != "cancelled":
                    final_patch = {"status": "cancelled"}

                if confirmed_dead and not final_patch.get("containment_unresolved"):
                    if tree is not None:
                        tree.close()
                    self._clear_runtime(run_id)
                    self._procs.pop(run_id, None)
                    self._trees.pop(run_id, None)
                    self._active_reservations.discard(run_id)
                    self._cancelling.discard(run_id)
                    self._threads.pop(run_id, None)
                else:
                    if proc is not None:
                        self._procs[run_id] = proc
                    if tree is not None:
                        self._trees[run_id] = tree
                    if final_patch.get("status") == "completed":
                        final_patch["status"] = "failed"
                    if run["mode"] == "final_gate":
                        final_patch["verdict"] = "INVALID"
                        final_patch["p0_count"] = None
                        final_patch["p1_count"] = None
                    final_patch["containment_unresolved"] = True
                    final_patch["error"] = "Subprocess tree termination not yet confirmed; workspace remains locked."
                final_patch["finished_at"] = finished_ts
                # R13-P1-02: Apply complete authoritative outcome (with containment overrides already resolved) in one atomic update!
                run.update(final_patch)
                self._save_meta(run)
                snap = dict(run)
            if snap is not None:
                self._publish(run_id, "status", {"run": snap})
                self._publish(run_id, "done", {"run": snap})

    def cancel_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            run = self._runs.get(run_id)
            if run is None:
                return None
            self._cancelling.add(run_id)
            proc = self._procs.get(run_id)
            tree = self._trees.get(run_id)
            worker = self._threads.get(run_id)
        if tree is not None and not tree.is_tree_dead():
            tree.terminate_tree()
        elif proc is not None and proc.poll() is None:
            self._terminate_and_confirm(proc)
        # P1-05: Wait for worker thread to confirm process-tree termination and release reservation cleanly!
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=5.0)
        with self._lock:
            run = self._runs[run_id]
            proc_after = self._procs.get(run_id)
            tree_after = self._trees.get(run_id)
            tree_confirmed_dead = (
                tree_after.is_tree_dead()
                if tree_after is not None
                else (proc_after is not None and proc_after.poll() is not None)
            )
            if (tree_after is not None or proc_after is not None) and tree_confirmed_dead:
                if tree_after is not None:
                    tree_after.close()
                self._clear_runtime(run_id)
                self._procs.pop(run_id, None)
                self._trees.pop(run_id, None)
                self._active_reservations.discard(run_id)
                self._cancelling.discard(run_id)
                self._threads.pop(run_id, None)
            still_active = run_id in self._active_reservations
            if not still_active and run["status"] == "running":
                run["status"] = "cancelled"
                run["finished_at"] = run.get("finished_at") or utc_now_iso()
                self._save_meta(run)
            snap = dict(run)
        return snap
