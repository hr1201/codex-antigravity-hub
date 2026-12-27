"""Linux PR_SET_CHILD_SUBREAPER process-tree containment wrapper for POSIX runs (R7-P1-05).

Ensures that even detached descendants using os.setsid(), scrubbed environments (env={}),
and close_fds=True are reparented to this per-run subreaper instead of PID 1, then
terminated and reaped until waitpid(-1) returns ECHILD before the run can finish.
"""
from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

PR_SET_CHILD_SUBREAPER = 36
SUBREAPER_CLEANUP_TIMEOUT_SEC = 3.0


def _enable_subreaper() -> bool:
    if not sys.platform.startswith("linux"):
        return False
    try:
        libc = ctypes.CDLL(None, use_last_error=True)
        libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
        libc.prctl.restype = ctypes.c_int
        return libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) == 0
    except Exception:
        return False


def _discover_descendants(my_pid: int, child_pgid: int | None, marker: str, proc_root: Path = Path("/proc")) -> set[int]:
    """Find every non-zombie descendant by PPID chain from my_pid, original PGID, or run marker."""
    children_by_ppid: dict[int, list[int]] = {}
    pgid_matches: set[int] = set()
    marker_matches: set[int] = set()
    marker_bytes = f"CODEX_HUB_RUN_MARKER={marker}".encode("utf-8") if marker else b""

    if not proc_root.is_dir():
        return set()
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == my_pid:
            continue
        try:
            stat_txt = (entry / "stat").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        rparen = stat_txt.rfind(")")
        if rparen == -1:
            continue
        fields = stat_txt[rparen + 2 :].split()
        if len(fields) < 3 or fields[0] == "Z":
            continue
        try:
            ppid = int(fields[1])
            pgid = int(fields[2])
        except ValueError:
            continue
        children_by_ppid.setdefault(ppid, []).append(pid)
        if child_pgid is not None and pgid == child_pgid:
            pgid_matches.add(pid)
        if marker_bytes:
            try:
                if marker_bytes in (entry / "environ").read_bytes():
                    marker_matches.add(pid)
            except OSError:
                pass

    found: set[int] = set(pgid_matches) | set(marker_matches)
    stack = list(children_by_ppid.get(my_pid, []))
    while stack:
        cur = stack.pop()
        if cur not in found:
            found.add(cur)
            stack.extend(children_by_ppid.get(cur, []))
    return found


def _reap_all_nonblocking() -> bool:
    """Reap finished children; return True ONLY when the kernel reports ECHILD (no remaining children)."""
    while True:
        try:
            pid, _status = os.waitpid(-1, os.WNOHANG)
            if pid == 0:
                return False
        except ChildProcessError:
            return True


def _terminate_and_reap_all(
    my_pid: int,
    child_pgid: int | None,
    marker: str,
    timeout_sec: float = SUBREAPER_CLEANUP_TIMEOUT_SEC,
) -> bool:
    deadline = time.monotonic() + timeout_sec
    escalate_at = time.monotonic() + 0.25
    sent_kill = False
    while time.monotonic() < deadline:
        if child_pgid is not None:
            try:
                os.killpg(child_pgid, signal.SIGKILL if sent_kill else signal.SIGTERM)
            except OSError:
                pass
        descendants = _discover_descendants(my_pid, child_pgid, marker)
        sig = signal.SIGKILL if sent_kill else signal.SIGTERM
        for pid in descendants:
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        if _reap_all_nonblocking() and not _discover_descendants(my_pid, child_pgid, marker):
            return True
        if not sent_kill and time.monotonic() >= escalate_at:
            sent_kill = True
        time.sleep(0.03)
    return _reap_all_nonblocking() and not _discover_descendants(my_pid, child_pgid, marker)


def _write_cleanup_confirmation(confirm_file: str, marker: str) -> bool:
    """R10-P1-02: Atomically persist positive cleanup confirmation ONLY after kernel ECHILD & zero descendants."""
    if not confirm_file:
        return True
    try:
        target = Path(confirm_file)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        payload = f"CLEANUP_OK:{marker}\n"
        with tmp.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
        return True
    except Exception:
        return False


def _signal_ready_fd(ready_fd: int | None) -> None:
    """Signal parent RunManager that PR_SET_CHILD_SUBREAPER & SIGTERM handlers are installed."""
    if ready_fd is None:
        return
    try:
        os.write(ready_fd, b"R")
    except OSError:
        pass
    try:
        os.close(ready_fd)
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    marker = ""
    confirm_file = ""
    ready_fd: int | None = None
    if "--" not in args:
        sys.stderr.write("ERROR: _posix_subreaper requires -- <command...>\n")
        return 125
    sep = args.index("--")
    opts, target = args[:sep], args[sep + 1 :]
    i = 0
    while i < len(opts):
        if opts[i] == "--marker" and i + 1 < len(opts):
            marker = opts[i + 1]
            i += 2
        elif opts[i] == "--confirm-file" and i + 1 < len(opts):
            confirm_file = opts[i + 1]
            i += 2
        elif opts[i] == "--ready-fd" and i + 1 < len(opts):
            try:
                ready_fd = int(opts[i + 1])
            except ValueError:
                return 125
            i += 2
        else:
            i += 1
    if not target:
        return 125
    if confirm_file:
        try:
            Path(confirm_file).unlink(missing_ok=True)
        except Exception:
            return 125
    if not _enable_subreaper():
        sys.stderr.write("ERROR: Failed to enable PR_SET_CHILD_SUBREAPER.\n")
        return 125

    my_pid = os.getpid()
    cancelled = {"flag": False}

    def _on_signal(_signum: int, _frame: object) -> None:
        cancelled["flag"] = True

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    _signal_ready_fd(ready_fd)

    if cancelled["flag"]:
        if not _write_cleanup_confirmation(confirm_file, marker):
            sys.stderr.write("ERROR: Failed to write cleanup confirmation file.\n")
            return 125
        return 143

    proc = subprocess.Popen(target, start_new_session=True)
    child_pgid = proc.pid

    rc: int | None = None
    while rc is None:
        if cancelled["flag"]:
            if not _terminate_and_reap_all(my_pid, child_pgid, marker, timeout_sec=SUBREAPER_CLEANUP_TIMEOUT_SEC):
                sys.stderr.write("ERROR: Failed to terminate and reap all descendants on cancellation.\n")
                return 125
            if not _write_cleanup_confirmation(confirm_file, marker):
                sys.stderr.write("ERROR: Failed to write cleanup confirmation file.\n")
                return 125
            return 143
        try:
            rc = proc.wait(timeout=0.05)
        except subprocess.TimeoutExpired:
            continue

    if not _terminate_and_reap_all(my_pid, child_pgid, marker, timeout_sec=SUBREAPER_CLEANUP_TIMEOUT_SEC):
        sys.stderr.write("ERROR: Failed to terminate and reap all reparented descendants.\n")
        return 125
    if not _write_cleanup_confirmation(confirm_file, marker):
        sys.stderr.write("ERROR: Failed to write cleanup confirmation file.\n")
        return 125
    return int(rc)


if __name__ == "__main__":
    raise SystemExit(main())
