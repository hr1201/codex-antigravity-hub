from __future__ import annotations

import argparse
import json
import mimetypes
import platform
import queue
import signal
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.runner import (
    DEFAULT_MAX_BUNDLE_BYTES,
    HubRunError,
    RunManager,
    build_source_bundle,
    validate_workspace,
)
from server.scanner import scan_workspace

APP_VERSION = "1.0.0"
HUB_CLIENT_HEADER = "codex-antigravity-hub"
MAX_JSON_BODY_BYTES = 2 * 1024 * 1024


class HubServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        dist_dir: Path,
        run_manager: RunManager,
        allowed_roots: list[Path] | None = None,
        dev_cors: bool = False,
    ) -> None:
        self.dist_dir = Path(dist_dir).resolve()
        self.run_manager = run_manager
        self.allowed_roots = allowed_roots
        self.dev_cors = dev_cors
        super().__init__(server_address, handler_cls)

    def allowed_origins(self) -> set[str]:
        port = self.server_address[1]
        origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
        if self.dev_cors:
            origins |= {"http://127.0.0.1:5173", "http://localhost:5173"}
        return origins


class HubRequestHandler(BaseHTTPRequestHandler):
    server: HubServer  # type: ignore[assignment]
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        origin = self.headers.get("Origin")
        if origin and origin in self.server.allowed_origins():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(raw)

    def _check_csrf(self) -> bool:
        client_hdr = (self.headers.get("X-Hub-Client") or "").strip()
        if client_hdr != HUB_CLIENT_HEADER:
            self._send_json(
                403,
                {"ok": False, "code": "FORBIDDEN_ORIGIN", "error": "Missing or invalid X-Hub-Client header."},
            )
            return False
        origin = (self.headers.get("Origin") or "").strip()
        if not origin or origin not in self.server.allowed_origins():
            self._send_json(
                403,
                {"ok": False, "code": "FORBIDDEN_ORIGIN", "error": "Missing or disallowed Origin header on POST request."},
            )
            return False
        return True

    def _read_json_body(self) -> dict[str, Any] | None:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            self._send_json(400, {"ok": False, "code": "BAD_REQUEST", "error": "Invalid Content-Length."})
            return None
        if length < 0 or length > MAX_JSON_BODY_BYTES:
            self._send_json(413, {"ok": False, "code": "PAYLOAD_TOO_LARGE", "error": "Request body too large."})
            return None
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json(400, {"ok": False, "code": "INVALID_JSON", "error": "Malformed JSON request body."})
            return None
        if not isinstance(data, dict):
            self._send_json(400, {"ok": False, "code": "INVALID_JSON", "error": "JSON body must be an object."})
            return None
        return data

    def do_OPTIONS(self) -> None:
        origin = (self.headers.get("Origin") or "").strip()
        self.send_response(204)
        if origin and origin in self.server.allowed_origins():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Hub-Client")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path

        if path == "/api/health":
            ci = self.server.run_manager.codex_info
            self._send_json(
                200,
                {
                    "ok": True,
                    "mode": "local",
                    "version": APP_VERSION,
                    "platform": platform.system(),
                    "python_version": platform.python_version(),
                    "codex_found": ci["found"],
                    "codex_path": ci["path"],
                    "codex_version": ci["version"],
                    "capabilities": ci["capabilities"],
                },
            )
            return

        if path == "/api/runs":
            self._send_json(200, {"ok": True, "runs": self.server.run_manager.list_runs()})
            return

        if path.startswith("/api/runs/") and path.endswith("/events"):
            run_id = path[len("/api/runs/") : -len("/events")].strip("/")
            self._handle_sse(run_id)
            return

        if path.startswith("/api/runs/"):
            run_id = path[len("/api/runs/") :].strip("/")
            detail = self.server.run_manager.get_run_detail(run_id)
            if detail is None:
                self._send_json(404, {"ok": False, "code": "RUN_NOT_FOUND", "error": "Run not found."})
                return
            self._send_json(200, {"ok": True, **detail})
            return

        if path.startswith("/api/"):
            self._send_json(404, {"ok": False, "code": "NOT_FOUND", "error": f"Unknown endpoint: {path}"})
            return

        self._serve_static(path)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path

        if not self._check_csrf():
            return

        body = self._read_json_body()
        if body is None:
            return

        if path == "/api/bundle-preview":
            try:
                ws = validate_workspace(str(body.get("workspace") or ""), self.server.allowed_roots)
                inc = body.get("include_globs")
                exc = body.get("exclude_dirs")
                if inc is not None and (not isinstance(inc, list) or not all(isinstance(x, str) for x in inc)):
                    raise ValueError("include_globs must be a list of strings.")
                if exc is not None and (not isinstance(exc, list) or not all(isinstance(x, str) for x in exc)):
                    raise ValueError("exclude_dirs must be a list of strings.")
                raw_mb = body.get("max_bytes")
                if raw_mb is not None and isinstance(raw_mb, bool):
                    raise ValueError("max_bytes must be an integer.")
                mb = int(raw_mb) if raw_mb is not None else DEFAULT_MAX_BUNDLE_BYTES
                res = build_source_bundle(
                    ws,
                    include_globs=inc or [],
                    exclude_dirs=exc or [],
                    max_bytes=mb,
                )
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "file_count": res["file_count"],
                        "total_bytes": res["total_bytes"],
                        "truncated": res["truncated"],
                        "unreadable_files": res["unreadable_files"],
                        "files": res["files"],
                    },
                )
            except (ValueError, TypeError) as exc:
                self._send_json(422, {"ok": False, "code": "INVALID_REQUEST", "error": str(exc)})
            return

        if path == "/api/secret-scan":
            try:
                ws = validate_workspace(str(body.get("workspace") or ""), self.server.allowed_roots)
                pats = body.get("custom_patterns")
                if pats is not None and not isinstance(pats, list):
                    raise ValueError("custom_patterns must be a list of regex strings.")
                res = scan_workspace(ws, custom_patterns=pats or [])
                self._send_json(200, {"ok": True, **res})
            except (ValueError, TypeError) as exc:
                self._send_json(422, {"ok": False, "code": "INVALID_REQUEST", "error": str(exc)})
            return

        if path == "/api/runs":
            try:
                run = self.server.run_manager.start_run(body)
                self._send_json(202, {"ok": True, "run": run})
            except HubRunError as exc:
                self._send_json(exc.status, {"ok": False, "code": exc.code, "error": exc.message})
            return

        if path.startswith("/api/runs/") and path.endswith("/cancel"):
            run_id = path[len("/api/runs/") : -len("/cancel")].strip("/")
            res = self.server.run_manager.cancel_run(run_id)
            if res is None:
                self._send_json(404, {"ok": False, "code": "RUN_NOT_FOUND", "error": "Run not found."})
                return
            self._send_json(200, {"ok": True, "run": res})
            return

        self._send_json(404, {"ok": False, "code": "NOT_FOUND", "error": f"Unknown endpoint: {path}"})

    def _handle_sse(self, run_id: str) -> None:
        sub = self.server.run_manager.subscribe(run_id)
        if sub is None:
            self._send_json(404, {"ok": False, "code": "RUN_NOT_FOUND", "error": "Run not found."})
            return
        backlog, run_snap, q = sub
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        origin = self.headers.get("Origin")
        if origin and origin in self.server.allowed_origins():
            self.send_header("Access-Control-Allow-Origin", origin)
        self.end_headers()

        def _emit(event: str, data: dict[str, Any]) -> bool:
            try:
                frame = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")
                self.wfile.write(frame)
                self.wfile.flush()
                return True
            except OSError:
                return False

        try:
            for line in backlog:
                if not _emit("log", {"line": line}):
                    return
            if not _emit("status", {"run": run_snap}):
                return
            if run_snap["status"] != "running":
                _emit("done", {"run": run_snap})
                return

            while True:
                try:
                    ev, data = q.get(timeout=15.0)
                except queue.Empty:
                    # R8-P1-11: Reconcile authoritative run state on every heartbeat timeout so terminal state is never stuck!
                    latest = self.server.run_manager.get_run_snapshot(run_id)
                    if latest is not None and latest.get("status") != "running":
                        _emit("status", {"run": latest})
                        _emit("done", {"run": latest})
                        return
                    try:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                    except OSError:
                        return
                    continue
                if not _emit(ev, data):
                    return
                if ev == "done":
                    return
        finally:
            self.server.run_manager.unsubscribe(run_id, q)

    def _serve_static(self, raw_path: str) -> None:
        dist_root = self.server.dist_dir
        decoded = urllib.parse.unquote(raw_path).lstrip("/")
        if ".." in Path(decoded).parts:
            self._send_json(403, {"ok": False, "code": "FORBIDDEN_PATH", "error": "Invalid path."})
            return

        target: Path | None = None
        if decoded:
            try:
                cand = (dist_root / decoded).resolve()
                cand.relative_to(dist_root)
                if cand.is_file():
                    target = cand
            except (OSError, ValueError):
                self._send_json(403, {"ok": False, "code": "FORBIDDEN_PATH", "error": "Invalid path."})
                return

        if target is None:
            index = dist_root / "index.html"
            try:
                index_resolved = index.resolve()
                index_resolved.relative_to(dist_root)
            except (OSError, ValueError):
                self._send_json(403, {"ok": False, "code": "FORBIDDEN_PATH", "error": "Invalid path."})
                return
            if not index_resolved.is_file():
                self._send_json(
                    404,
                    {
                        "ok": False,
                        "code": "DIST_NOT_BUILT",
                        "error": "Frontend web/dist not built yet. Run: npm --prefix web run build",
                    },
                )
                return
            target = index_resolved

        ctype, _ = mimetypes.guess_type(str(target))
        raw = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def create_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8788,
    dist_dir: Path | None = None,
    runs_dir: Path | None = None,
    allowed_roots: list[Path] | None = None,
    dev_cors: bool = False,
    codex_cmd_override: list[str] | None = None,
) -> HubServer:
    repo_root = Path(__file__).resolve().parents[1]
    resolved_dist = Path(dist_dir).resolve() if dist_dir else (repo_root / "web" / "dist")
    resolved_runs = Path(runs_dir).resolve() if runs_dir else (repo_root / ".hub-runs")
    manager = RunManager(
        resolved_runs,
        allowed_roots=allowed_roots,
        codex_cmd_override=codex_cmd_override,
    )
    return HubServer(
        (host, int(port)),
        HubRequestHandler,
        dist_dir=resolved_dist,
        run_manager=manager,
        allowed_roots=allowed_roots,
        dev_cors=dev_cors,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Codex x Antigravity Hub local companion server (zero dependencies).")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8788, help="Port (default: 8788)")
    parser.add_argument("--dist", default=None, help="Path to built frontend web/dist")
    parser.add_argument("--runs-dir", default=None, help="Directory to persist run logs & gate reports")
    parser.add_argument("--allowed-roots", default="", help="Optional comma-separated root paths to confine workspaces")
    parser.add_argument("--dev-cors", action="store_true", help="Allow Vite dev server origin (:5173)")
    parser.add_argument("--open", action="store_true", help="Open the local UI in default web browser")
    args = parser.parse_args(argv)

    roots = [Path(x.strip()) for x in args.allowed_roots.split(",") if x.strip()] or None
    srv = create_server(
        host=args.host,
        port=args.port,
        dist_dir=Path(args.dist) if args.dist else None,
        runs_dir=Path(args.runs_dir) if args.runs_dir else None,
        allowed_roots=roots,
        dev_cors=args.dev_cors,
    )
    url = f"http://{args.host}:{srv.server_address[1]}"
    print(f"[codex-antigravity-hub] Local companion server listening at {url}", flush=True)
    if args.open:
        webbrowser.open(url)
    def _request_shutdown(_signum: int, _frame: Any) -> None:
        threading.Thread(target=srv.shutdown, daemon=True).start()

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _request_shutdown)
            except Exception:
                pass

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[codex-antigravity-hub] Shutting down...", flush=True)
    finally:
        # R8-P1-04: Drain and terminate all active subprocess trees BEFORE closing server!
        srv.shutdown()
        srv.run_manager.shutdown(timeout_sec=10.0)
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
