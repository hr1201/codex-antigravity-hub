from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.hub import create_server
from server.runner import (
    build_source_bundle,
    parse_gate_report,
    validate_screenshots,
    validate_workspace,
)
from server.scanner import scan_workspace

HUB_HEADER = {"X-Hub-Client": "codex-antigravity-hub"}


def _http_json(
    url: str,
    *,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = dict(headers or {})
    if data is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"raw": raw}
        return err.code, payload


def _start_test_server(tmp_path: Path, *, codex_cmd: list[str] | None = None, allowed_roots: list[Path] | None = None):
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    (dist_dir / "index.html").write_text("<!doctype html><html><body>Hub UI</body></html>", encoding="utf-8")
    (tmp_path / "outside_secret.txt").write_text("TOP_SECRET", encoding="utf-8")
    runs_dir = tmp_path / "runs"
    srv = create_server(
        host="127.0.0.1",
        port=0,
        dist_dir=dist_dir,
        runs_dir=runs_dir,
        allowed_roots=allowed_roots,
        codex_cmd_override=codex_cmd,
    )
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv, f"http://127.0.0.1:{port}", port


def test_health_and_csrf_guards(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    srv, base, _port = _start_test_server(tmp_path)
    try:
        st, body = _http_json(f"{base}/api/health")
        assert st == 200
        assert body["ok"] is True
        assert body["mode"] == "local"
        assert "python_version" in body

        # Missing X-Hub-Client header -> 403 FORBIDDEN_ORIGIN
        st_no_hdr, err_no_hdr = _http_json(f"{base}/api/secret-scan", method="POST", body={"workspace": str(ws)})
        assert st_no_hdr == 403 and err_no_hdr["code"] == "FORBIDDEN_ORIGIN"

        # Cross-origin POST even WITH X-Hub-Client -> 403 FORBIDDEN_ORIGIN
        st_evil, err_evil = _http_json(
            f"{base}/api/secret-scan",
            method="POST",
            body={"workspace": str(ws)},
            headers={**HUB_HEADER, "Origin": "https://evil.example"},
        )
        assert st_evil == 403 and err_evil["code"] == "FORBIDDEN_ORIGIN"

        # Same-origin POST with X-Hub-Client -> 200
        st_ok, ok_body = _http_json(
            f"{base}/api/secret-scan",
            method="POST",
            body={"workspace": str(ws)},
            headers={**HUB_HEADER, "Origin": base},
        )
        assert st_ok == 200 and ok_body["ok"] is True
    finally:
        srv.shutdown()
        srv.server_close()


def test_workspace_and_screenshot_validation(tmp_path: Path) -> None:
    ws = tmp_path / "project_a"
    ws.mkdir()
    img_in_ws = ws / "shot.png"
    img_in_ws.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    # Copy outside workspace & outside temp -> use a non-temp location only if tmp_path isn't inside tempdir;
    # test forbidden extension and non-existent file regardless of temp location!
    txt_in_ws = ws / "notes.txt"
    txt_in_ws.write_text("hello", encoding="utf-8")

    # Root directory rejected
    fs_root = Path(ws.anchor)
    with pytest.raises(ValueError):
        validate_workspace(str(fs_root))

    # Sensitive .ssh directory rejected
    fake_ssh = tmp_path / ".ssh"
    fake_ssh.mkdir()
    with pytest.raises(ValueError):
        validate_workspace(str(fake_ssh))

    # Allowed roots confinement works
    assert validate_workspace(str(ws), allowed_roots=[tmp_path]) == ws.resolve()
    with pytest.raises(ValueError):
        validate_workspace(str(ws), allowed_roots=[other_dir])

    # Screenshots: valid PNG in workspace and in temp allowed; non-image rejected
    temp_png = Path(tempfile.gettempdir()) / f"hub_test_{int(time.time() * 1000)}.png"
    temp_png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 16)
    try:
        validated = validate_screenshots([str(img_in_ws), str(temp_png)], ws)
        assert len(validated) == 2
        with pytest.raises(ValueError):
            validate_screenshots([str(txt_in_ws)], ws)
    finally:
        temp_png.unlink(missing_ok=True)


def test_bundle_preview_and_final_gate_overflow_413(tmp_path: Path) -> None:
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "src").mkdir()
    (ws / "src" / "app.py").write_text("print('hello')\n" * 100, encoding="utf-8")
    (ws / ".venv").mkdir()
    (ws / ".venv" / "ignored.py").write_text("should be skipped", encoding="utf-8")
    (ws / "node_modules").mkdir()
    (ws / "node_modules" / "ignored.js").write_text("should be skipped", encoding="utf-8")

    preview = build_source_bundle(ws, include_globs=["src/**/*.py", "**/*.js"], exclude_dirs=[], max_bytes=100_000)
    assert preview["file_count"] == 1
    assert preview["files"][0]["path"] == "src/app.py"
    assert preview["truncated"] is False

    # Server final_gate run exceeding max_bytes MUST fail closed with 413 BUNDLE_TOO_LARGE
    srv, base, _port = _start_test_server(tmp_path, codex_cmd=[sys.executable, "-c", "print('noop')"])
    try:
        st, body = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={
                "mode": "final_gate",
                "workspace": str(ws),
                "model": "gpt-6.3-astra",
                "effort": "xhigh",
                "prompt": "Audit this.",
                "include_globs": ["src/**/*.py"],
                "max_bytes": 120,
            },
        )
        assert st == 413 and body["code"] == "BUNDLE_TOO_LARGE"
    finally:
        srv.shutdown()
        srv.server_close()


def test_secret_scanner_detects_keys_and_passes_clean(tmp_path: Path) -> None:
    clean_ws = tmp_path / "clean_repo"
    clean_ws.mkdir()
    (clean_ws / "main.py").write_text("def greet(name: str) -> str:\n    return f'Hello {name}'\n", encoding="utf-8")
    res_clean = scan_workspace(clean_ws)
    assert res_clean["scanned_files"] == 1 and res_clean["hit_count"] == 0

    dirty_ws = tmp_path / "dirty_repo"
    dirty_ws.mkdir()
    fake_gkey = "AIza" + "SyA1234567890abcdefghijklmno"
    fake_gh = "ghp_" + "1234567890abcdefghijklmnopqrstuvwx"
    (dirty_ws / "leak.env.txt").write_text(
        f"KEY1={fake_gkey}\n"
        f"KEY2={fake_gh}\n"
        "CUSTOM=corp-internal.local\n",
        encoding="utf-8",
    )
    res_dirty = scan_workspace(dirty_ws, custom_patterns=[r"corp-internal\.local"])
    assert res_dirty["hit_count"] >= 3
    rules = {h["rule"] for h in res_dirty["hits"]}
    assert "google_api_key" in rules and "github_token" in rules and "custom_1" in rules


def test_verdict_parser_and_fail_closed_invalid() -> None:
    r_pass = parse_gate_report("Summary ok\nP0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n", mode="final_gate")
    assert r_pass == {"verdict": "PASS", "p0_count": 0, "p1_count": 0}

    r_table = parse_gate_report(
        "| Severity | Count |\n|---|---:|\n| P0 — Critical | **2** |\n| P1 — High | **5** |\n\nGATE_VERDICT: FAIL",
        mode="final_gate",
    )
    assert r_table == {"verdict": "FAIL", "p0_count": 2, "p1_count": 5}

    # Missing GATE_VERDICT in final_gate MUST fail closed as INVALID
    r_missing = parse_gate_report("Looks pretty good overall!", mode="final_gate")
    assert r_missing["verdict"] == "INVALID"


def test_mocked_codex_run_sse_cancel_workspace_lock_and_static_confinement(tmp_path: Path) -> None:
    ws = tmp_path / "demo_ws"
    ws.mkdir()
    (ws / "app.py").write_text("x = 1\n", encoding="utf-8")

    # Fake codex binary: reads stdin, writes -o report.md, supports --sleep for lock/cancel test
    fake_codex = tmp_path / "fake_codex.py"
    fake_codex.write_text(
        "import sys, time, pathlib\n"
        "args = sys.argv[1:]\n"
        "data = sys.stdin.read()\n"
        "out_file = None\n"
        "if '-o' in args:\n"
        "    out_file = args[args.index('-o') + 1]\n"
        "if 'SLEEP_RUN' in data:\n"
        "    print('sleeping...', flush=True)\n"
        "    time.sleep(5.0)\n"
        "print('stream line 1', flush=True)\n"
        "report = '# Gate Report\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n'\n"
        "if out_file:\n"
        "    pathlib.Path(out_file).write_text(report, encoding='utf-8')\n"
        "print('done', flush=True)\n",
        encoding="utf-8",
    )

    srv, base, _port = _start_test_server(tmp_path, codex_cmd=[sys.executable, str(fake_codex)])
    try:
        # 1. Path traversal attempt on static SPA serving MUST NOT leak outside_secret.txt
        req = urllib.request.Request(f"{base}/../outside_secret.txt")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                txt = resp.read().decode("utf-8")
                assert "TOP_SECRET" not in txt
        except urllib.error.HTTPError as err:
            assert err.code in (400, 403, 404)

        # 2. Successful final_gate run -> SSE events + persisted PASS report
        st, started = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={
                "mode": "final_gate",
                "workspace": str(ws),
                "model": "gpt-6.3-astra",
                "effort": "xhigh",
                "prompt": "Audit app",
                "include_globs": ["*.py"],
            },
        )
        assert st == 202
        run_id = started["run"]["id"]

        # Read SSE stream until done event
        sse_events: list[str] = []
        with urllib.request.urlopen(f"{base}/api/runs/{run_id}/events", timeout=10) as sse_resp:
            for raw_line in sse_resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if line.startswith("event:"):
                    ev = line.split(":", 1)[1].strip()
                    sse_events.append(ev)
                    if ev == "done":
                        break
        assert "done" in sse_events

        st_get, detail = _http_json(f"{base}/api/runs/{run_id}")
        assert st_get == 200
        assert detail["run"]["status"] == "completed"
        assert detail["run"]["verdict"] == "PASS"
        assert detail["run"]["p0_count"] == 0
        assert "GATE_VERDICT: PASS" in detail["report_markdown"]

        # 3. Canonicalized write-workspace conflict (ws vs ws + trailing slash) -> 409 WORKSPACE_BUSY, then cancel!
        st_w1, w1 = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={
                "mode": "track_dev",
                "allow_write": True,
                "workspace": str(ws),
                "model": "gpt-6.3-astra",
                "effort": "high",
                "prompt": "SLEEP_RUN task",
            },
        )
        assert st_w1 == 202
        w1_id = w1["run"]["id"]

        st_w2, w2_err = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={
                "mode": "blind_review",
                "workspace": f"{ws.as_posix()}/.",
                "model": "gpt-6.3-astra",
                "effort": "high",
                "prompt": "Overlapping review",
            },
        )
        assert st_w2 == 409 and w2_err["code"] == "WORKSPACE_BUSY"

        # Cancel active run cleanly
        st_c, c_res = _http_json(
            f"{base}/api/runs/{w1_id}/cancel",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={},
        )
        assert st_c == 200 and c_res["run"]["status"] == "cancelled"
    finally:
        srv.shutdown()
        srv.server_close()


def test_audit_regressions_dotfile_globs_verdicts_nesting_types_and_concurrency(tmp_path: Path) -> None:
    # 1. Dot-prefixed globs (.github/workflows/*.yml) MUST NOT lose their leading dot!
    ws = tmp_path / "dot_repo"
    (ws / ".github" / "workflows").mkdir(parents=True)
    (ws / ".github" / "workflows" / "ci.yml").write_text("name: CI\n", encoding="utf-8")
    (ws / "sub").mkdir()
    (ws / "sub" / "mod.py").write_text("x = 1\n" * 60, encoding="utf-8")
    bundled = build_source_bundle(ws, include_globs=[".github/workflows/*.yml"], exclude_dirs=[], max_bytes=100_000)
    assert bundled["file_count"] == 1
    assert bundled["files"][0]["path"] == ".github/workflows/ci.yml"

    # 2. Strict verdict parsing: echoed prompt templates and contradictory P0>0 MUST NOT parse as PASS!
    r_echo = parse_gate_report("Remember to emit GATE_VERDICT: PASS|FAIL at the end.", mode="final_gate")
    assert r_echo["verdict"] == "INVALID"
    r_contra = parse_gate_report("P0_COUNT: 1\nP1_COUNT: 0\nGATE_VERDICT: PASS\n", mode="final_gate")
    assert r_contra["verdict"] != "PASS"

    # 3. Server checks: type validation (422), empty final_gate globs still enforce 413 overflow,
    #    leading-hyphen model rejected (422), parent/child workspace overlap (409), crash != PASS, and 429 max-3 cap!
    fake_codex = tmp_path / "fake_audit_codex.py"
    fake_codex.write_text(
        "import sys, time, pathlib\n"
        "args = sys.argv[1:]\n"
        "data = sys.stdin.read()\n"
        "out_file = args[args.index('-o') + 1] if '-o' in args else None\n"
        "if 'CRASH_WITH_PASS' in data:\n"
        "    if out_file:\n"
        "        pathlib.Path(out_file).write_text('GATE_VERDICT: PASS\\n', encoding='utf-8')\n"
        "    sys.exit(1)\n"
        "if 'SLEEP_LOCK' in data:\n"
        "    time.sleep(5.0)\n",
        encoding="utf-8",
    )
    srv, base, _port = _start_test_server(tmp_path, codex_cmd=[sys.executable, str(fake_codex)])
    try:
        # Bad types -> 422 (never 500)
        st_bad_int, _ = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={"mode": "final_gate", "workspace": str(ws), "prompt": "hi", "max_bytes": "not-an-int"},
        )
        assert st_bad_int == 422

        st_bad_list, _ = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={"mode": "final_gate", "workspace": str(ws), "prompt": "hi", "include_globs": "not-a-list"},
        )
        assert st_bad_list == 422

        st_bad_model, _ = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={"mode": "blind_review", "workspace": str(ws), "prompt": "hi", "model": "-bad-flag"},
        )
        assert st_bad_model == 422

        # Empty include_globs on final_gate MUST still bundle default **/* and return 413 when over max_bytes!
        st_empty_413, body_413 = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={"mode": "final_gate", "workspace": str(ws), "prompt": "hi", "include_globs": [], "max_bytes": 120},
        )
        assert st_empty_413 == 413 and body_413["code"] == "BUNDLE_TOO_LARGE"

        # Non-zero exit code MUST NEVER yield verdict == PASS!
        st_cr, cr_start = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={"mode": "final_gate", "workspace": str(ws), "prompt": "CRASH_WITH_PASS", "include_globs": [".github/workflows/*.yml"]},
        )
        assert st_cr == 202
        cr_id = cr_start["run"]["id"]
        for _ in range(40):
            _, det = _http_json(f"{base}/api/runs/{cr_id}")
            if det["run"]["status"] != "running":
                break
            time.sleep(0.05)
        assert det["run"]["status"] == "failed" and det["run"]["verdict"] == "INVALID"

        # Nested child workspace overlap blocked with 409 WORKSPACE_BUSY, plus 429 TOO_MANY_RUNS at 4th run!
        st_p, p_run = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={"mode": "track_dev", "allow_write": True, "workspace": str(ws), "prompt": "SLEEP_LOCK"},
        )
        assert st_p == 202
        p_id = p_run["run"]["id"]

        st_child, child_err = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={"mode": "blind_review", "workspace": str(ws / "sub"), "prompt": "SLEEP_LOCK"},
        )
        assert st_child == 409 and child_err["code"] == "WORKSPACE_BUSY"

        # Fill slots 2 and 3 on separate workspaces -> 4th run gets 429 TOO_MANY_RUNS!
        other_ids = [p_id]
        for idx in (1, 2):
            ow = tmp_path / f"ws_other_{idx}"
            ow.mkdir()
            st_o, o_run = _http_json(
                f"{base}/api/runs",
                method="POST",
                headers={**HUB_HEADER, "Origin": base},
                body={"mode": "blind_review", "workspace": str(ow), "prompt": "SLEEP_LOCK"},
            )
            assert st_o == 202
            other_ids.append(o_run["run"]["id"])
        ow3 = tmp_path / "ws_other_3"
        ow3.mkdir()
        st_429, err_429 = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={"mode": "blind_review", "workspace": str(ow3), "prompt": "SLEEP_LOCK"},
        )
        assert st_429 == 429 and err_429["code"] == "TOO_MANY_RUNS"

        for rid in other_ids:
            _http_json(f"{base}/api/runs/{rid}/cancel", method="POST", headers={**HUB_HEADER, "Origin": base}, body={})
    finally:
        srv.shutdown()
        srv.server_close()
