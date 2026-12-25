from __future__ import annotations

import glob
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from server.scanner import BINARY_SUFFIXES, DEFAULT_SKIP_DIRS

SENSITIVE_DIR_NAMES = frozenset({".ssh", ".aws", ".gnupg", ".kube"})
SENSITIVE_POSIX_PREFIXES = ("/etc", "/system", "/private/etc", "/root")
SENSITIVE_WINDOWS_NAMES = frozenset({"windows", "system32", "program files", "program files (x86)"})
ALLOWED_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp"})
DEFAULT_MAX_BUNDLE_BYTES = 1_500_000
MAX_CONCURRENT_RUNS = 3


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


def build_source_bundle(
    workspace: Path,
    include_globs: list[str] | None = None,
    exclude_dirs: list[str] | None = None,
    max_bytes: int = DEFAULT_MAX_BUNDLE_BYTES,
) -> dict[str, Any]:
    root = Path(workspace).resolve()
    if not root.is_dir():
        raise ValueError(f"Workspace not found: {workspace}")

    globs = [str(g).strip() for g in (include_globs or []) if str(g).strip()]
    if not globs:
        globs = ["**/*"]
    matchers = [_glob_to_regex(g) for g in globs]
    skip_dirs = (
        DEFAULT_SKIP_DIRS
        | SENSITIVE_DIR_NAMES
        | frozenset(str(d).strip() for d in (exclude_dirs or []) if str(d).strip())
    )
    cap = max(100, int(max_bytes or DEFAULT_MAX_BUNDLE_BYTES))

    files_meta: list[dict[str, Any]] = []
    parts: list[str] = []
    total_bytes = 0
    truncated = False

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
            if path.suffix.lower() in BINARY_SUFFIXES:
                continue

            rel_posix = rel.as_posix()
            if not any(m.match(rel_posix) for m in matchers):
                continue

            try:
                raw = resolved.read_bytes()
            except OSError:
                continue
            if b"\x00" in raw[:4096]:
                continue

            text = raw.decode("utf-8", errors="replace")
            block = f"\n===== FILE: {rel_posix} =====\n{text}\n"
            block_bytes = len(block.encode("utf-8"))
            if total_bytes + block_bytes > cap:
                truncated = True
                break
            total_bytes += block_bytes
            files_meta.append({"path": rel_posix, "bytes": len(raw)})
            parts.append(block)
        if truncated:
            break

    return {
        "file_count": len(files_meta),
        "total_bytes": total_bytes,
        "truncated": truncated,
        "files": files_meta,
        "content": "\n".join(parts),
    }


def parse_gate_report(markdown: str, mode: str) -> dict[str, Any]:
    text = str(markdown or "")
    # Strictly match standalone anchored verdict lines (rejects echoed "GATE_VERDICT: PASS|FAIL" templates!)
    verdicts = re.findall(
        r"^\s*(?:\*{0,2}|`?)GATE_VERDICT\s*:\s*(PASS|FAIL)(?:\*{0,2}|`?)\s*$",
        text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    verdict: str | None = verdicts[-1].upper() if verdicts else ("INVALID" if mode == "final_gate" else None)

    p0_count: int | None = None
    p1_count: int | None = None

    m_p0 = re.findall(r"^\s*(?:\*{0,2}|`?)P0_COUNT\s*:\s*(\d+)(?:\*{0,2}|`?)\s*$", text, flags=re.IGNORECASE | re.MULTILINE)
    m_p1 = re.findall(r"^\s*(?:\*{0,2}|`?)P1_COUNT\s*:\s*(\d+)(?:\*{0,2}|`?)\s*$", text, flags=re.IGNORECASE | re.MULTILINE)
    if m_p0:
        p0_count = int(m_p0[-1])
    if m_p1:
        p1_count = int(m_p1[-1])

    if p0_count is None:
        m_tbl0 = re.search(r"\|\s*P0[^|\n]*\|\s*\*{0,2}(\d+)\*{0,2}\s*\|", text, flags=re.IGNORECASE)
        if m_tbl0:
            p0_count = int(m_tbl0.group(1))
    if p1_count is None:
        m_tbl1 = re.search(r"\|\s*P1[^|\n]*\|\s*\*{0,2}(\d+)\*{0,2}\s*\|", text, flags=re.IGNORECASE)
        if m_tbl1:
            p1_count = int(m_tbl1.group(1))

    # Fail-closed: NEVER allow PASS when any P0 or P1 blocker count is > 0!
    if verdict == "PASS" and ((p0_count is not None and p0_count > 0) or (p1_count is not None and p1_count > 0)):
        verdict = "FAIL"

    return {"verdict": verdict, "p0_count": p0_count, "p1_count": p1_count}


def detect_codex_cli(codex_cmd_override: list[str] | None = None) -> dict[str, Any]:
    if codex_cmd_override:
        return {
            "found": True,
            "cmd": list(codex_cmd_override),
            "path": codex_cmd_override[0],
            "version": "override",
            "capabilities": {
                "supports_effort": True,
                "supports_no_subagents": True,
                "supports_approve_for_me": True,
            },
        }

    candidate: str | None = None
    env_bin = os.environ.get("CODEX_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        candidate = env_bin
    if not candidate:
        candidate = shutil.which("codex")
    if not candidate and os.name == "nt":
        winapps_alias = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps" / "codex.exe"
        if winapps_alias.is_file():
            candidate = str(winapps_alias)
    if not candidate and os.name == "nt":
        matches = sorted(glob.glob(r"C:\Program Files\WindowsApps\OpenAI.Codex_*\app\resources\codex.exe"))
        if matches:
            candidate = matches[-1]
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
                    candidate = str(cand_exe)
        except Exception:
            pass

    if not candidate:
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
        self._procs: dict[str, subprocess.Popen[str]] = {}
        self._cancelling: set[str] = set()
        self._logs: dict[str, list[str]] = {}
        self._subscribers: dict[str, list[queue.Queue[tuple[str, dict[str, Any]]]]] = {}
        self._load_persisted_runs()

    def _load_persisted_runs(self) -> None:
        for meta_file in sorted(self.runs_dir.glob("*/meta.json")):
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                if isinstance(meta, dict) and meta.get("id"):
                    if meta.get("status") == "running":
                        meta["status"] = "failed"
                        meta["error"] = "Interrupted by server restart"
                    self._runs[str(meta["id"])] = meta
            except Exception:
                continue

    def _save_meta(self, run: dict[str, Any]) -> None:
        rdir = self.runs_dir / run["id"]
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "meta.json").write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")

    def _publish(self, run_id: str, event: str, data: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers.get(run_id) or [])
        for q in subs:
            try:
                q.put_nowait((event, data))
            except queue.Full:
                pass

    def list_runs(self) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._runs.values())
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

    def subscribe(self, run_id: str) -> tuple[list[str], dict[str, Any], queue.Queue[tuple[str, dict[str, Any]]]] | None:
        with self._lock:
            if run_id not in self._runs:
                return None
            run_copy = dict(self._runs[run_id])
            backlog = list(self._logs.get(run_id) or [])
            q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue(maxsize=500)
            if run_copy["status"] == "running":
                self._subscribers.setdefault(run_id, []).append(q)
            return backlog, run_copy, q

    def unsubscribe(self, run_id: str, q: queue.Queue[tuple[str, dict[str, Any]]]) -> None:
        with self._lock:
            subs = self._subscribers.get(run_id)
            if subs and q in subs:
                subs.remove(q)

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

        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise HubRunError(422, "INVALID_PROMPT", "prompt cannot be empty.")

        allow_write = bool(payload.get("allow_write", False)) and mode == "track_dev"
        raw_globs = payload.get("include_globs") if "include_globs" in payload else payload.get("bundle_globs")
        if raw_globs is not None and not isinstance(raw_globs, list):
            raise HubRunError(422, "INVALID_REQUEST", "include_globs must be a list of glob strings.")
        raw_excludes = payload.get("exclude_dirs")
        if raw_excludes is not None and not isinstance(raw_excludes, list):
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

        stdin_text = prompt
        bundled_count = 0
        bundled_bytes = 0
        # Enforce bundle-preview parity: final_gate ALWAYS bundles (default **/* when globs empty) and fails closed on 413!
        should_bundle = (mode == "final_gate") or (mode == "blind_review" and bool(include_globs))
        if should_bundle:
            bundle = build_source_bundle(ws, include_globs=include_globs, exclude_dirs=exclude_dirs, max_bytes=max_bytes)
            if mode == "final_gate" and bundle["truncated"]:
                raise HubRunError(
                    413,
                    "BUNDLE_TOO_LARGE",
                    f"Final Gate source bundle exceeded {max_bytes} bytes; narrow include_globs before launching.",
                )
            bundled_count = bundle["file_count"]
            bundled_bytes = bundle["total_bytes"]
            stdin_text = prompt + "\n" + bundle["content"]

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
        with self._lock:
            active_runs = [
                r for rid, r in self._runs.items()
                if r["status"] == "running" or rid in self._procs
            ]
            if len(active_runs) >= MAX_CONCURRENT_RUNS:
                raise HubRunError(429, "TOO_MANY_RUNS", f"Maximum {MAX_CONCURRENT_RUNS} concurrent runs reached.")
            for ar in active_runs:
                ar_ws = Path(ar["workspace"]).resolve()
                if _paths_overlap(ar_ws, ws) and (ar["allow_write"] or allow_write):
                    raise HubRunError(
                        409,
                        "WORKSPACE_BUSY",
                        "Another active run holds write access or overlaps a write run on this workspace.",
                    )

            run_id = f"run_{uuid.uuid4().hex[:10]}"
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

            run_record: dict[str, Any] = {
                "id": run_id,
                "mode": mode,
                "workspace": str(ws),
                "workspace_key": ws_key,
                "model": model,
                "effort": effort,
                "allow_write": allow_write,
                "bundled_files": bundled_count,
                "bundled_bytes": bundled_bytes,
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
            self._runs[run_id] = run_record
            self._logs[run_id] = []
            self._save_meta(run_record)

        worker = threading.Thread(
            target=self._execute_subprocess,
            args=(run_id, argv, ws, stdin_text, report_path),
            daemon=True,
        )
        worker.start()
        return dict(run_record)

    def _execute_subprocess(
        self,
        run_id: str,
        argv: list[str],
        ws: Path,
        stdin_text: str,
        report_path: Path,
    ) -> None:
        log_file = self.runs_dir / run_id / "run.log"
        proc: subprocess.Popen[str] | None = None
        try:
            with self._lock:
                if self._runs[run_id]["status"] == "cancelled" or run_id in self._cancelling:
                    self._runs[run_id]["status"] = "cancelled"
                    return
            proc = subprocess.Popen(
                argv,
                cwd=str(ws),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
            )
            cancelled_during_spawn = False
            with self._lock:
                if self._runs[run_id]["status"] == "cancelled" or run_id in self._cancelling:
                    cancelled_during_spawn = True
                    self._runs[run_id]["status"] = "cancelled"
                else:
                    self._procs[run_id] = proc
            if cancelled_during_spawn:
                try:
                    proc.terminate()
                    proc.wait(timeout=2.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                return

            def _feed_stdin() -> None:
                try:
                    assert proc is not None and proc.stdin is not None
                    proc.stdin.write(stdin_text)
                    proc.stdin.flush()
                    proc.stdin.close()
                except Exception:
                    pass

            feeder = threading.Thread(target=_feed_stdin, daemon=True)
            feeder.start()

            with log_file.open("w", encoding="utf-8") as fh:
                assert proc.stdout is not None
                for raw_line in proc.stdout:
                    line = raw_line.rstrip("\r\n")
                    fh.write(line + "\n")
                    fh.flush()
                    with self._lock:
                        buf = self._logs.setdefault(run_id, [])
                        buf.append(line)
                        if len(buf) > 2000:
                            del buf[:500]
                    self._publish(run_id, "log", {"line": line})

            feeder.join(timeout=2.0)
            exit_code = proc.wait()

            report_md = report_path.read_text(encoding="utf-8", errors="replace") if report_path.is_file() else ""
            with self._lock:
                run = self._runs[run_id]
                self._procs.pop(run_id, None)
                was_cancelled = (run["status"] == "cancelled") or (run_id in self._cancelling)
                if was_cancelled:
                    run["status"] = "cancelled"
                else:
                    run["exit_code"] = exit_code
                    run["status"] = "completed" if exit_code == 0 else "failed"
                    parsed = parse_gate_report(report_md, run["mode"])
                    if exit_code != 0:
                        run["verdict"] = "INVALID" if run["mode"] == "final_gate" else None
                    else:
                        run["verdict"] = parsed["verdict"]
                    run["p0_count"] = parsed["p0_count"]
                    run["p1_count"] = parsed["p1_count"]
                    if exit_code != 0 and not run.get("error"):
                        run["error"] = f"Process exited with code {exit_code}"
                run["finished_at"] = utc_now_iso()
                self._save_meta(run)
                snap = dict(run)
            self._publish(run_id, "status", {"run": snap})
            self._publish(run_id, "done", {"run": snap})
        except Exception as exc:
            with self._lock:
                self._procs.pop(run_id, None)
                run = self._runs[run_id]
                if run["status"] != "cancelled":
                    run["status"] = "failed"
                    run["error"] = str(exc)
                run["finished_at"] = utc_now_iso()
                self._save_meta(run)
                snap = dict(run)
            self._publish(run_id, "status", {"run": snap})
            self._publish(run_id, "done", {"run": snap})

    def cancel_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            run = self._runs.get(run_id)
            if run is None:
                return None
            self._cancelling.add(run_id)
            proc = self._procs.get(run_id)
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
        with self._lock:
            run = self._runs[run_id]
            self._procs.pop(run_id, None)
            self._cancelling.discard(run_id)
            if run["status"] in ("running", "cancelled"):
                run["status"] = "cancelled"
                run["finished_at"] = run.get("finished_at") or utc_now_iso()
                self._save_meta(run)
            snap = dict(run)
        self._publish(run_id, "status", {"run": snap})
        self._publish(run_id, "done", {"run": snap})
        return snap
