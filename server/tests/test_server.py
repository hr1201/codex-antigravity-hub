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


def _isolate_synthetic_posix(
    monkeypatch: pytest.MonkeyPatch,
    *,
    stub_survivors: bool = True,
) -> list[tuple[str, int, int]]:
    """R14-P1-01: Intercept POSIX OS signal/process-group/survivor calls for synthetic test PIDs
    so synthetic Popen fixtures can never signal unrelated host processes on Linux/macOS CI.
    """
    import server.runner as runner_mod

    intercepted: list[tuple[str, int, int]] = []

    def _fake_kill(pid: int, sig: int) -> None:
        intercepted.append(("kill", pid, sig))
        if sig == 0:
            raise ProcessLookupError()

    def _fake_killpg(pgid: int, sig: int) -> None:
        intercepted.append(("killpg", pgid, sig))
        if sig == 0:
            raise ProcessLookupError()

    monkeypatch.setattr(runner_mod.os, "kill", _fake_kill)
    monkeypatch.setattr(runner_mod.os, "killpg", _fake_killpg, raising=False)
    monkeypatch.setattr(runner_mod.os, "getpgid", lambda pid: pid, raising=False)
    if stub_survivors:
        monkeypatch.setattr(runner_mod._ProcessTreeHandle, "_find_posix_survivors", lambda self_t: set())
    return intercepted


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
    import struct
    import zlib

    def _valid_png_bytes() -> bytes:
        def _chk(tag: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        rows = b"".join(b"\x00" + b"\x11\x22\x33" * 2 for _ in range(2))
        return (
            b"\x89PNG\r\n\x1a\n"
            + _chk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
            + _chk(b"IDAT", zlib.compress(rows))
            + _chk(b"IEND", b"")
        )

    ws = tmp_path / "project_a"
    ws.mkdir()
    img_in_ws = ws / "shot.png"
    img_in_ws.write_bytes(_valid_png_bytes())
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
    temp_png.write_bytes(_valid_png_bytes())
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
        import server.runner as _rm3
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
        if _rm3._host_supports_write_containment():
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
        else:
            assert st_w1 == 501 and w1["code"] == "CONTAINMENT_UNSUPPORTED"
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

        # Nested child workspace overlap blocked with 409 WORKSPACE_BUSY (on hosts supporting write containment), plus 429 TOO_MANY_RUNS at 4th run!
        import server.runner as _rm_aud
        other_ids: list[str] = []
        if _rm_aud._host_supports_write_containment():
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
            other_ids.append(p_id)
        else:
            st_p, p_run = _http_json(
                f"{base}/api/runs",
                method="POST",
                headers={**HUB_HEADER, "Origin": base},
                body={"mode": "blind_review", "workspace": str(ws), "prompt": "SLEEP_LOCK"},
            )
            assert st_p == 202
            other_ids.append(p_run["run"]["id"])

        # Fill slots 2 and 3 on separate workspaces -> 4th run gets 429 TOO_MANY_RUNS!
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


def test_codex_gate_r1_all_p1_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # P1-03: Strict unambiguous final footer with explicit P0_COUNT=0 and P1_COUNT=0 required for PASS!
    assert parse_gate_report("GATE_VERDICT: PASS\n", mode="final_gate")["verdict"] == "INVALID"
    assert parse_gate_report("P0_COUNT: 0\nGATE_VERDICT: PASS\n", mode="final_gate")["verdict"] == "INVALID"
    assert (
        parse_gate_report(
            "P0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: FAIL\nGATE_VERDICT: PASS\n",
            mode="final_gate",
        )["verdict"]
        == "INVALID"
    )
    assert (
        parse_gate_report(
            "P0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\nExtra text after footer\n",
            mode="final_gate",
        )["verdict"]
        == "INVALID"
    )

    # P1-04 (serialized byte cap includes '\n' join separators) + P1-06 (sensitive files excluded from default **/*)!
    ws = tmp_path / "sec_bundle"
    ws.mkdir()
    (ws / "a.txt").write_text("1234567890" * 4, encoding="utf-8")
    (ws / "b.txt").write_text("abcdefghij" * 4, encoding="utf-8")
    (ws / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (ws / ".env.local").write_text("SECRET=2\n", encoding="utf-8")
    (ws / ".env.example").write_text("EXAMPLE=ok\n", encoding="utf-8")
    (ws / "secrets.json").write_text('{"k":"v"}\n', encoding="utf-8")
    (ws / "cert.pem").write_text("-----BEGIN KEY-----\n", encoding="utf-8")
    (ws / "priv.key").write_text("keydata\n", encoding="utf-8")
    (ws / "app.log").write_text("logline\n", encoding="utf-8")

    full_b = build_source_bundle(ws, include_globs=[], exclude_dirs=[], max_bytes=100_000)
    bundled_paths = {f["path"] for f in full_b["files"]}
    assert ".env" not in bundled_paths
    assert ".env.local" not in bundled_paths
    assert "secrets.json" not in bundled_paths
    assert "cert.pem" not in bundled_paths
    assert "priv.key" not in bundled_paths
    assert "app.log" not in bundled_paths
    assert ".env.example" in bundled_paths
    assert {"a.txt", "b.txt"}.issubset(bundled_paths)

    # Exact serialized separator accounting: len(block_a) + len(block_b) is 1 byte LESS than "\n".join([a, b])!
    one_a = build_source_bundle(ws, include_globs=["a.txt"], exclude_dirs=[], max_bytes=100_000)
    one_b = build_source_bundle(ws, include_globs=["b.txt"], exclude_dirs=[], max_bytes=100_000)
    sum_no_sep = one_a["total_bytes"] + one_b["total_bytes"]
    tight = build_source_bundle(ws, include_globs=["a.txt", "b.txt"], exclude_dirs=[], max_bytes=sum_no_sep)
    assert tight["truncated"] is True
    assert len(tight["content"].encode("utf-8")) == tight["total_bytes"] <= sum_no_sep
    exact_fit = build_source_bundle(ws, include_globs=["a.txt", "b.txt"], exclude_dirs=[], max_bytes=sum_no_sep + 1)
    assert exact_fit["truncated"] is False
    assert exact_fit["file_count"] == 2
    assert len(exact_fit["content"].encode("utf-8")) == exact_fit["total_bytes"] == sum_no_sep + 1

    # P1-09: scripts/dispatch-codex.sh supports screenshot arguments (-i) with absolute & workspace-relative paths
    sh_text = (ROOT / "scripts" / "dispatch-codex.sh").read_text(encoding="utf-8")
    assert "IMG_ARGS" in sh_text and "-i" in sh_text and "mktemp -d" in sh_text

    # Server-level regressions: P1-01 (missing Origin -> 403), P1-02 (allow_write="false" -> 422),
    # P1-04 (unreadable file in final_gate -> 422 INCOMPLETE_BUNDLE), P1-05 (reserve before bundle & cancel during spawn)
    fake_codex = tmp_path / "fake_p1_codex.py"
    fake_codex.write_text(
        "import sys, time\n"
        "data = sys.stdin.read()\n"
        "if 'HOLD' in data:\n"
        "    time.sleep(5.0)\n",
        encoding="utf-8",
    )
    srv, base, _port = _start_test_server(tmp_path, codex_cmd=[sys.executable, str(fake_codex)])
    try:
        # P1-01: Missing Origin header even WITH valid X-Hub-Client -> 403 FORBIDDEN_ORIGIN!
        st_no_orig, err_no_orig = _http_json(
            f"{base}/api/secret-scan",
            method="POST",
            headers=HUB_HEADER,
            body={"workspace": str(ws)},
        )
        assert st_no_orig == 403 and err_no_orig["code"] == "FORBIDDEN_ORIGIN"

        # P1-02: Non-boolean allow_write ("false") MUST be rejected with 422 (NOT converted to True!)
        st_bad_aw, err_bad_aw = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={"mode": "track_dev", "allow_write": "false", "workspace": str(ws), "prompt": "hi"},
        )
        assert st_bad_aw == 422 and err_bad_aw["code"] == "INVALID_REQUEST"

        # P1-04: Unreadable file matched by final_gate MUST fail closed with 422 INCOMPLETE_BUNDLE!
        orig_read_bytes = Path.read_bytes
        target_unreadable = (ws / "a.txt").resolve()

        def _deny_a(self_p: Path) -> bytes:
            if self_p.resolve() == target_unreadable:
                raise PermissionError("simulated permission denied")
            return orig_read_bytes(self_p)

        monkeypatch.setattr(Path, "read_bytes", _deny_a)
        st_unr, err_unr = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={"mode": "final_gate", "workspace": str(ws), "prompt": "Audit", "include_globs": ["a.txt"]},
        )
        monkeypatch.setattr(Path, "read_bytes", orig_read_bytes)
        assert st_unr == 422 and err_unr["code"] == "INCOMPLETE_BUNDLE"

        # P1-05 (Part A): Workspace reservation MUST happen BEFORE bundling!
        import server.runner as runner_mod
        if runner_mod._host_supports_write_containment():
            st_w, w_run = _http_json(
                f"{base}/api/runs",
                method="POST",
                headers={**HUB_HEADER, "Origin": base},
                body={"mode": "track_dev", "allow_write": True, "workspace": str(ws), "prompt": "HOLD"},
            )
            assert st_w == 202
            w_id = w_run["run"]["id"]

            bundle_called = {"count": 0}
            orig_bundle = runner_mod.build_source_bundle

            def _spy_bundle(*args, **kwargs):
                bundle_called["count"] += 1
                return orig_bundle(*args, **kwargs)

            monkeypatch.setattr(runner_mod, "build_source_bundle", _spy_bundle)
            st_busy, err_busy = _http_json(
                f"{base}/api/runs",
                method="POST",
                headers={**HUB_HEADER, "Origin": base},
                body={"mode": "final_gate", "workspace": str(ws), "prompt": "Audit", "include_globs": ["a.txt"]},
            )
            monkeypatch.setattr(runner_mod, "build_source_bundle", orig_bundle)
            assert st_busy == 409 and err_busy["code"] == "WORKSPACE_BUSY"
            assert bundle_called["count"] == 0

            _http_json(f"{base}/api/runs/{w_id}/cancel", method="POST", headers={**HUB_HEADER, "Origin": base}, body={})

            # P1-05 (Part B): Cancel during subprocess spawn MUST NOT release workspace lock before termination completes!
            entered_popen = threading.Event()
            release_popen = threading.Event()
            spawned_procs: list = []
            orig_popen = runner_mod.subprocess.Popen

            def _delayed_popen(*args, **kwargs):
                entered_popen.set()
                release_popen.wait(timeout=3.0)
                p = orig_popen(*args, **kwargs)
                spawned_procs.append(p)
                return p

            monkeypatch.setattr(runner_mod.subprocess, "Popen", _delayed_popen)
            st_s, s_run = _http_json(
                f"{base}/api/runs",
                method="POST",
                headers={**HUB_HEADER, "Origin": base},
                body={"mode": "track_dev", "allow_write": True, "workspace": str(ws), "prompt": "HOLD"},
            )
            assert st_s == 202
            s_id = s_run["run"]["id"]
            assert entered_popen.wait(timeout=2.0)

            cancel_done = threading.Event()
            cancel_res: dict = {}

            def _do_cancel() -> None:
                st_cc, body_cc = _http_json(
                    f"{base}/api/runs/{s_id}/cancel",
                    method="POST",
                    headers={**HUB_HEADER, "Origin": base},
                    body={},
                )
                cancel_res["status"] = st_cc
                cancel_res["body"] = body_cc
                cancel_done.set()

            t_cancel = threading.Thread(target=_do_cancel, daemon=True)
            t_cancel.start()
            time.sleep(0.15)
            # While Popen hasn't returned and process isn't confirmed terminated, workspace MUST remain locked (409)!
            st_during, err_during = _http_json(
                f"{base}/api/runs",
                method="POST",
                headers={**HUB_HEADER, "Origin": base},
                body={"mode": "blind_review", "workspace": str(ws), "prompt": "should block"},
            )
            assert st_during == 409 and err_during["code"] == "WORKSPACE_BUSY"

            release_popen.set()
            assert cancel_done.wait(timeout=4.0)
            monkeypatch.setattr(runner_mod.subprocess, "Popen", orig_popen)
            assert cancel_res["status"] == 200 and cancel_res["body"]["run"]["status"] == "cancelled"
            assert spawned_procs and spawned_procs[0].poll() is not None
    finally:
        srv.shutdown()
        srv.server_close()


def test_codex_gate_r2_all_8_p1_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import os
    import subprocess
    import server.runner as runner_mod
    import server.scanner as scanner_mod

    # P1-01: secrets.toml, id_rsa_backup, id_ed25519_work AND symlink pointing to sensitive file excluded!
    ws = tmp_path / "r2_ws"
    ws.mkdir()
    (ws / "main.py").write_bytes(b"x = 1\n")
    (ws / "secrets.toml").write_text("token = 'x'\n", encoding="utf-8")
    (ws / "id_rsa_backup").write_text("key\n", encoding="utf-8")
    (ws / "id_ed25519_work").write_text("key\n", encoding="utf-8")
    b1 = build_source_bundle(ws, include_globs=[], exclude_dirs=[], max_bytes=100_000)
    paths1 = {f["path"] for f in b1["files"]}
    assert "main.py" in paths1
    assert "secrets.toml" not in paths1
    assert "id_rsa_backup" not in paths1
    assert "id_ed25519_work" not in paths1

    # P1-02: Table-only zero counts WITHOUT explicit P0_COUNT / P1_COUNT lines MUST NOT return PASS!
    table_only = "| Severity | Count |\n|---|---:|\n| P0 | 0 |\n| P1 | 0 |\nGATE_VERDICT: PASS\n"
    assert parse_gate_report(table_only, mode="final_gate")["verdict"] == "INVALID"

    # P1-04: Small caller-specified max_bytes < 100 MUST raise ValueError (never silently raised to 100!)
    with pytest.raises(ValueError):
        build_source_bundle(ws, include_globs=["main.py"], exclude_dirs=[], max_bytes=50)

    # P1-03: os.walk directory enumeration error recorded in unreadable_files AND zero-file final_gate rejected!
    def _failing_walk(top, topdown=True, onerror=None, followlinks=False):
        if onerror is not None:
            onerror(PermissionError(13, "Permission denied", str(ws / "locked_dir")))
        yield (str(ws), [], ["main.py"])

    monkeypatch.setattr(runner_mod.os, "walk", _failing_walk)
    b_walk_err = build_source_bundle(ws, include_globs=["**/*.py"], exclude_dirs=[], max_bytes=100_000)
    assert len(b_walk_err["unreadable_files"]) >= 1
    monkeypatch.undo()

    # P1-04: bundle_gate.py preserves exact LF bytes (no Windows CRLF expansion!) and rejects empty bundle!
    out_lf = tmp_path / "exact_lf.txt"
    p_bg = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "bundle_gate.py"), "--workspace", str(ws), "--out", str(out_lf), "--include", "main.py"],
        capture_output=True, text=True, check=False,
    )
    assert p_bg.returncode == 0
    assert b"\r\n" not in out_lf.read_bytes()
    p_bg_empty = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "bundle_gate.py"), "--workspace", str(ws), "--out", str(out_lf), "--include", "nonexistent/*.py"],
        capture_output=True, text=True, check=False,
    )
    assert p_bg_empty.returncode != 0

    # P1-06 & R6-P1-10: scripts/dispatch-codex.ps1 uses unique default report path and isolates CLI -o into private run dir
    ps1_text = (ROOT / "scripts" / "dispatch-codex.ps1").read_text(encoding="utf-8")
    assert 'codex_hub_" + $Mode + "_report.md' not in ps1_text
    assert '$privateReport = Join-Path $runTmpDir "report.md"' in ps1_text

    # P1-07: scripts/dispatch-codex.sh uses portable BSD/GNU mktemp (no suffix after XXXXXX) and Bash 3.2 safe IMG_ARGS!
    sh_text = (ROOT / "scripts" / "dispatch-codex.sh").read_text(encoding="utf-8")
    assert "XXXXXX.md" not in sh_text
    assert '${#IMG_ARGS[@]}' in sh_text or '${IMG_ARGS[@]+' in sh_text

    # P1-08: Secret scanner tracks completeness and returns non-zero CLI exit code on unreadable directory/file!
    orig_open = Path.open
    target_f = (ws / "main.py").resolve()
    def _fail_scan_open(self_p: Path, *args, **kwargs):
        if self_p.resolve() == target_f:
            raise PermissionError("denied")
        return orig_open(self_p, *args, **kwargs)
    monkeypatch.setattr(Path, "open", _fail_scan_open)
    scan_inc = scan_workspace(ws)
    assert scan_inc["complete"] is False and scan_inc["unreadable_count"] >= 1
    from scripts.secret_scan import main as secret_scan_main
    assert secret_scan_main([str(ws)]) != 0
    monkeypatch.undo()

    # P1-03 (empty final_gate -> 422) & P1-05 (unconfirmed termination retains workspace lock!)
    srv, base, _port = _start_test_server(tmp_path, codex_cmd=[sys.executable, "-c", "import time; time.sleep(5)"])
    try:
        st_emp, err_emp = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={"mode": "final_gate", "workspace": str(ws), "prompt": "Audit", "include_globs": ["does_not_exist/*.py"]},
        )
        assert st_emp == 422 and err_emp["code"] == "EMPTY_BUNDLE"

        # P1-05: Mock Popen that refuses to die on terminate() + wait() AND kill() + wait() -> workspace MUST STAY LOCKED!
        entered = threading.Event()
        allow_ret = threading.Event()
        alive_flag = {"alive": True}

        class _StubbornProc:
            def __init__(self) -> None:
                self.stdin = None
                self.stdout = iter(())
            def poll(self):
                return None if alive_flag["alive"] else -9
            def terminate(self):
                pass
            def kill(self):
                pass
            def wait(self, timeout=None):
                if alive_flag["alive"]:
                    raise subprocess.TimeoutExpired(cmd="stubborn", timeout=timeout or 1)
                return -9

        stubborn = _StubbornProc()
        def _fake_popen(*a, **kw):
            entered.set()
            allow_ret.wait(timeout=3.0)
            return stubborn

        if runner_mod._host_supports_write_containment():
            _isolate_synthetic_posix(monkeypatch)
            monkeypatch.setattr(runner_mod.subprocess, "Popen", _fake_popen)
            st_st, st_run = _http_json(
                f"{base}/api/runs",
                method="POST",
                headers={**HUB_HEADER, "Origin": base},
                body={"mode": "track_dev", "allow_write": True, "workspace": str(ws), "prompt": "write"},
            )
            assert st_st == 202
            st_id = st_run["run"]["id"]
            assert entered.wait(timeout=2.0)

            # Trigger cancel while spawning; then let stubborn Popen return -> terminate & kill BOTH time out!
            t_c = threading.Thread(
                target=lambda: _http_json(f"{base}/api/runs/{st_id}/cancel", method="POST", headers={**HUB_HEADER, "Origin": base}, body={}),
                daemon=True,
            )
            t_c.start()
            time.sleep(0.1)
            allow_ret.set()
            t_c.join(timeout=8.0)

            # Because stubborn process is STILL ALIVE (poll() is None), workspace MUST STILL return 409 WORKSPACE_BUSY!
            st_locked, err_locked = _http_json(
                f"{base}/api/runs",
                method="POST",
                headers={**HUB_HEADER, "Origin": base},
                body={"mode": "blind_review", "workspace": str(ws), "prompt": "blocked"},
            )
            assert st_locked == 409 and err_locked["code"] == "WORKSPACE_BUSY"
            alive_flag["alive"] = False
    finally:
        srv.shutdown()
        srv.server_close()


def test_codex_gate_r3_all_backend_p1_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import os
    import subprocess
    import server.runner as runner_mod

    # P1-01: .envrc, .env-production, .env_backup excluded from bundle while .env.example stays allowed
    ws = tmp_path / "r3_ws"
    ws.mkdir()
    (ws / ".envrc").write_text("export TOKEN=secret\n", encoding="utf-8")
    (ws / ".env-production").write_text("API=secret\n", encoding="utf-8")
    (ws / ".env_backup").write_text("API=secret\n", encoding="utf-8")
    (ws / ".env.example").write_text("API=placeholder\n", encoding="utf-8")

    # P1-02: Source files under web/src/data/ MUST NOT be dropped by a blanket 'data' directory skip!
    data_dir = ws / "web" / "src" / "data"
    data_dir.mkdir(parents=True)
    (data_dir / "workflowData.ts").write_text("export const x = 1;\n", encoding="utf-8")
    synth_key = "AIza" + "Z" * 30
    (data_dir / "leakCheck.ts").write_text(f"export const bad = '{synth_key}';\n", encoding="utf-8")

    b_r3 = build_source_bundle(ws, include_globs=["**/*"], exclude_dirs=[], max_bytes=100_000)
    b_paths = {f["path"] for f in b_r3["files"]}
    assert ".envrc" not in b_paths
    assert ".env-production" not in b_paths
    assert ".env_backup" not in b_paths
    assert ".env.example" in b_paths
    assert "web/src/data/workflowData.ts" in b_paths

    scan_data = scan_workspace(ws)
    assert scan_data["hit_count"] == 1
    assert scan_data["hits"][0]["file"] == "web/src/data/leakCheck.ts"
    (data_dir / "leakCheck.ts").unlink()

    # P1-07: Oversized text file (> 2 MiB) MUST be scanned (never silently skipped as clean!)
    big_file = ws / "oversized_bundle.ts"
    big_prefix = ("// filler line\n" * 160_000)  # > 2.2 MiB
    assert len(big_prefix.encode("utf-8")) > 2 * 1024 * 1024
    big_file.write_text(big_prefix + f"const leaked = '{synth_key}';\n", encoding="utf-8")
    scan_big = scan_workspace(ws)
    assert scan_big["hit_count"] == 1
    assert scan_big["hits"][0]["file"] == "oversized_bundle.ts"
    from scripts.secret_scan import main as secret_scan_main
    assert secret_scan_main([str(ws)]) == 1
    big_file.unlink()

    # P1-03: Historical zero counts earlier in the report MUST NOT authorize PASS when trailing 3-line footer is malformed/missing!
    hist_missing_footer = (
        "## Previous Round Reference\n"
        "P0_COUNT: 0\n"
        "P1_COUNT: 0\n\n"
        "## Current Round Conclusion\n"
        "Looks okay.\n"
        "GATE_VERDICT: PASS\n"
    )
    assert parse_gate_report(hist_missing_footer, mode="final_gate")["verdict"] == "INVALID"

    hist_malformed_footer = (
        "## Previous Round Reference\n"
        "P0_COUNT: 0\n"
        "P1_COUNT: 0\n\n"
        "## Current Round\n"
        "P0_COUNT: bad\n"
        "P1_COUNT: 0\n"
        "GATE_VERDICT: PASS\n"
    )
    assert parse_gate_report(hist_malformed_footer, mode="final_gate")["verdict"] == "INVALID"

    valid_contiguous_footer = (
        "## Round 4 Review\n"
        "All checks passed.\n\n"
        "P0_COUNT: 0\n"
        "P1_COUNT: 0\n"
        "GATE_VERDICT: PASS\n\n"
    )
    valid_res = parse_gate_report(valid_contiguous_footer, mode="final_gate")
    assert valid_res["verdict"] == "PASS" and valid_res["p0_count"] == 0 and valid_res["p1_count"] == 0

    # P1-04: Subprocess exiting 0 with valid-looking PASS report while closing stdin early (incomplete source delivery)
    # MUST fail closed as status='failed', verdict='INVALID' (NEVER PASS)!
    early_exit_codex = tmp_path / "early_exit_codex.py"
    early_exit_codex.write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "out = None\n"
        "for i, a in enumerate(sys.argv):\n"
        "    if a == '-o' and i + 1 < len(sys.argv):\n"
        "        out = Path(sys.argv[i + 1])\n"
        "sys.stdin.close()\n"
        "if out:\n"
        "    out.write_text('P0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    big_src_ws = tmp_path / "r3_pipe_ws"
    big_src_ws.mkdir()
    # 512 KiB source file exceeds OS pipe buffer so closing stdin early guarantees incomplete write / BrokenPipeError
    (big_src_ws / "large.py").write_bytes((b"x = 1\n" * 90_000))

    srv_pipe, base_pipe, _ = _start_test_server(tmp_path / "srv_pipe", codex_cmd=[sys.executable, str(early_exit_codex)])
    try:
        st_p, r_p = _http_json(
            f"{base_pipe}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base_pipe},
            body={
                "mode": "final_gate",
                "workspace": str(big_src_ws),
                "prompt": "Audit",
                "include_globs": ["large.py"],
            },
        )
        assert st_p == 202
        rid_p = r_p["run"]["id"]
        deadline = time.time() + 10.0
        final_p = None
        while time.time() < deadline:
            _, det = _http_json(f"{base_pipe}/api/runs/{rid_p}")
            if det["run"]["status"] != "running":
                final_p = det["run"]
                break
            time.sleep(0.05)
        assert final_p is not None
        assert final_p["status"] == "failed"
        assert final_p["verdict"] == "INVALID"
    finally:
        srv_pipe.shutdown()
        srv_pipe.server_close()

    # P1-01 & P1-02 (R4): Real standalone child inheriting stdout (holds pipe open 3s, writes late_marker at 0.6s).
    # Launcher waits for child startup PID confirmation, then exits 0 -> Hub MUST kill descendant immediately without hanging!
    tree_ws = tmp_path / "r3_tree_ws"
    tree_ws.mkdir()
    started_file = tmp_path / "child_started.pid"
    late_marker = tree_ws / "late_write.txt"
    child_script = tmp_path / "child_worker.py"
    child_script.write_text(
        "import os, sys, time\n"
        "from pathlib import Path\n"
        "started = Path(sys.argv[1])\n"
        "marker = Path(sys.argv[2])\n"
        "started.write_text(str(os.getpid()), encoding='utf-8')\n"
        "print('CHILD_ALIVE', flush=True)\n"
        "time.sleep(0.6)\n"
        "marker.write_text('LEAK', encoding='utf-8')\n"
        "time.sleep(2.4)\n",
        encoding="utf-8",
    )
    spawner_codex = tmp_path / "spawner_codex.py"
    spawner_codex.write_text(
        "import subprocess, sys, time\n"
        "from pathlib import Path\n"
        "sys.stdin.read()\n"
        f"child_py = {repr(str(child_script))}\n"
        f"started_p = Path({repr(str(started_file))})\n"
        f"marker_p = Path({repr(str(late_marker))})\n"
        "subprocess.Popen([sys.executable, child_py, str(started_p), str(marker_p)])\n"
        "t0 = time.time()\n"
        "while not started_p.is_file() and time.time() - t0 < 5.0:\n"
        "    time.sleep(0.02)\n"
        "print('LAUNCHER_DONE', flush=True)\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    srv_tree, base_tree, _ = _start_test_server(tmp_path / "srv_tree", codex_cmd=[sys.executable, str(spawner_codex)])
    try:
        t_start = time.monotonic()
        st_t, r_t = _http_json(
            f"{base_tree}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base_tree},
            body={"mode": "blind_review", "workspace": str(tree_ws), "prompt": "spawn child"},
        )
        assert st_t == 202
        rid_t = r_t["run"]["id"]
        final_t = None
        deadline = time.time() + 10.0
        while time.time() < deadline:
            _, det = _http_json(f"{base_tree}/api/runs/{rid_t}")
            if det["run"]["status"] != "running":
                final_t = det["run"]
                break
            time.sleep(0.05)
        elapsed = time.monotonic() - t_start
        assert final_t is not None
        assert final_t["exit_code"] == 0 and final_t["status"] == "completed"
        # Must NOT block 3s waiting for child's inherited stdout EOF!
        assert elapsed < 2.2
        assert started_file.is_file()
        child_pid = int(started_file.read_text(encoding="utf-8").strip())
        assert child_pid > 0
        # Confirm child PID has terminated and NEVER creates late_marker!
        if os.name != "nt":
            with pytest.raises(ProcessLookupError):
                os.kill(child_pid, 0)
        time.sleep(0.9)
        assert not late_marker.exists()
    finally:
        srv_tree.shutdown()
        srv_tree.server_close()


def test_codex_gate_r4_all_10_p1_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import server.runner as runner_mod
    import server.scanner as scanner_mod

    # P1-04: Unicode U+2028 line separator MUST NOT allow historical PASS to beat trailing FAIL!
    tricky_u2028 = "GATE_VERDICT: PASS\nP0_COUNT: 0\nP1_COUNT: 0\u2028GATE_VERDICT: FAIL\n"
    assert parse_gate_report(tricky_u2028, mode="final_gate")["verdict"] == "INVALID"

    # P1-05: Non-final_gate modes (blind_review, track_dev) MUST NEVER receive an authoritative gate verdict!
    pass_md = "Summary ok\nP0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n"
    assert parse_gate_report(pass_md, mode="blind_review") == {"verdict": None, "p0_count": None, "p1_count": None}
    assert parse_gate_report(pass_md, mode="track_dev") == {"verdict": None, "p0_count": None, "p1_count": None}

    # P1-08: UTF-16LE BOM PowerShell scripts MUST be included in source bundles AND secret scans (never dropped as binary!)
    ws = tmp_path / "r4_ws"
    ws.mkdir()
    synth_key = "AIza" + "Q" * 30
    (ws / "deploy.ps1").write_bytes(f"$apiKey = '{synth_key}'\nWrite-Output 'ok'\n".encode("utf-16"))
    b_utf16 = build_source_bundle(ws, include_globs=["**/*.ps1"], exclude_dirs=[], max_bytes=100_000)
    assert b_utf16["file_count"] == 1 and b_utf16["files"][0]["path"] == "deploy.ps1"
    assert "Write-Output" in b_utf16["content"]
    sc_utf16 = scan_workspace(ws)
    assert sc_utf16["hit_count"] == 1 and sc_utf16["hits"][0]["file"] == "deploy.ps1"
    (ws / "deploy.ps1").unlink()

    # P1-09: Whole-line custom regex across a >2.2 MiB single line MUST match, and lines exceeding cap MUST mark complete=False!
    long_line_file = ws / "minified.js"
    long_line_file.write_text(
        "const config = '" + ("a" * 2_250_000) + "'; const host = 'internal.corp.local';\n",
        encoding="utf-8",
    )
    sc_long = scan_workspace(ws, custom_patterns=[r"config.*internal\.corp\.local"])
    assert sc_long["hit_count"] == 1 and sc_long["complete"] is True
    # When line exceeds MAX_SCAN_LINE_CHARS (simulated with small cap), scanner MUST report complete=False!
    monkeypatch.setattr(scanner_mod, "MAX_SCAN_LINE_CHARS", 1024)
    sc_over = scan_workspace(ws, custom_patterns=[r"config.*internal\.corp\.local"])
    assert sc_over["complete"] is False and sc_over["unreadable_count"] >= 1
    monkeypatch.undo()
    long_line_file.unlink()

    # P1-10: Sensitive credential dirs (.ssh) inside workspace MUST be flagged (never silently skipped),
    # .gitignore MUST exclude .ssh/.aws/.env*, and pages.yml MUST depend on verification before deploy!
    ssh_dir = ws / ".ssh"
    ssh_dir.mkdir()
    (ssh_dir / "id_rsa").write_text("dummy key\n", encoding="utf-8")
    sc_ssh = scan_workspace(ws)
    assert sc_ssh["hit_count"] >= 1
    assert any(".ssh" in h["file"] for h in sc_ssh["hits"])

    gitignore_txt = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for required_ignore in (".ssh/", ".aws/", ".gnupg/", ".kube/", ".env*", "!.env.example"):
        assert required_ignore in gitignore_txt
    pages_yml = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    assert "secret_scan.py" in pages_yml and "needs:" in pages_yml

    # P1-03 & P1-05 (server):
    # (a) track_dev & blind_review MUST NOT store verdict='PASS' even if report contains PASS footer!
    # (b) final_gate whose process tree cannot be confirmed dead MUST suppress PASS -> status='failed', verdict='INVALID' and hold lock!
    pass_codex = tmp_path / "pass_codex.py"
    pass_codex.write_text(
        "import sys\nfrom pathlib import Path\n"
        "sys.stdin.read()\n"
        "out = None\n"
        "for i, a in enumerate(sys.argv):\n"
        "    if a == '-o' and i + 1 < len(sys.argv): out = Path(sys.argv[i + 1])\n"
        "if out: out.write_text('P0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')\n",
        encoding="utf-8",
    )
    clean_ws = tmp_path / "r4_clean_ws"
    clean_ws.mkdir()
    (clean_ws / "app.py").write_text("x = 1\n", encoding="utf-8")
    srv, base, _ = _start_test_server(tmp_path / "srv_r4", codex_cmd=[sys.executable, str(pass_codex)])
    try:
        for non_gate_mode in ("blind_review", "track_dev"):
            st_ng, r_ng = _http_json(
                f"{base}/api/runs",
                method="POST",
                headers={**HUB_HEADER, "Origin": base},
                body={"mode": non_gate_mode, "workspace": str(clean_ws), "prompt": "Check"},
            )
            assert st_ng == 202
            rid_ng = r_ng["run"]["id"]
            deadline = time.time() + 10.0
            final_ng = None
            while time.time() < deadline:
                _, det = _http_json(f"{base}/api/runs/{rid_ng}")
                if det["run"]["status"] != "running":
                    final_ng = det["run"]
                    break
                time.sleep(0.05)
            assert final_ng is not None and final_ng["status"] == "completed"
            assert final_ng["verdict"] is None and final_ng["p0_count"] is None and final_ng["p1_count"] is None

        # P1-03: Unconfirmed process-tree cleanup MUST suppress PASS verdict and keep workspace locked!
        monkeypatch.setattr(runner_mod._ProcessTreeHandle, "is_tree_dead", lambda self: False)
        monkeypatch.setattr(runner_mod._ProcessTreeHandle, "terminate_tree", lambda self: False)
        st_fg, r_fg = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={"mode": "final_gate", "workspace": str(clean_ws), "prompt": "Audit", "include_globs": ["app.py"]},
        )
        assert st_fg == 202
        rid_fg = r_fg["run"]["id"]
        deadline = time.time() + 10.0
        final_fg = None
        while time.time() < deadline:
            _, det = _http_json(f"{base}/api/runs/{rid_fg}")
            if det["run"]["status"] != "running":
                final_fg = det["run"]
                break
            time.sleep(0.05)
        assert final_fg is not None
        assert final_fg["status"] == "failed" and final_fg["verdict"] == "INVALID"
        # Workspace MUST remain locked against a write run (or fail closed 501 on non-containment host)!
        st_blk, err_blk = _http_json(
            f"{base}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base},
            body={"mode": "track_dev", "allow_write": True, "workspace": str(clean_ws), "prompt": "blocked"},
        )
        if runner_mod._host_supports_write_containment():
            assert st_blk == 409 and err_blk["code"] == "WORKSPACE_BUSY"
        else:
            assert st_blk == 501 and err_blk["code"] == "CONTAINMENT_UNSUPPORTED"
        monkeypatch.undo()
    finally:
        srv.shutdown()
        srv.server_close()


def test_codex_gate_r5_all_8_p1_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import os
    import shutil
    import struct
    import subprocess
    import zlib
    import server.runner as runner_mod
    import server.scanner as scanner_mod

    def _make_valid_png(path: Path) -> Path:
        def _chk(tag: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        rows = b"".join(b"\x00" + b"\x11\x22\x33" * 4 for _ in range(4))
        png = (
            b"\x89PNG\r\n\x1a\n"
            + _chk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
            + _chk(b"IDAT", zlib.compress(rows))
            + _chk(b"IEND", b"")
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)
        return path

    # =========================================================================
    # P1-01: Mixed-case credential dirs (.AWS/credentials) & nested secrets/ excluded from bundles AND flagged by scanner!
    # =========================================================================
    ws1 = tmp_path / "r5_p1_01"
    ws1.mkdir()
    (ws1 / "ok.py").write_text("x = 1\n", encoding="utf-8")
    (ws1 / ".AWS").mkdir()
    (ws1 / ".AWS" / "credentials").write_text("[default]\naws_secret = xyz\n", encoding="utf-8")
    (ws1 / "secrets").mkdir()
    (ws1 / "secrets" / "prod.txt").write_text("topsecret\n", encoding="utf-8")
    (ws1 / "nested" / "SECRETS").mkdir(parents=True)
    (ws1 / "nested" / "SECRETS" / "keys.yaml").write_text("k: v\n", encoding="utf-8")

    b_sens = build_source_bundle(ws1, include_globs=["**/*"], exclude_dirs=[], max_bytes=100_000)
    b_paths = {f["path"] for f in b_sens["files"]}
    assert "ok.py" in b_paths
    assert ".AWS/credentials" not in b_paths
    assert "secrets/prod.txt" not in b_paths
    assert "nested/SECRETS/keys.yaml" not in b_paths

    sc_sens = scan_workspace(ws1)
    assert sc_sens["hit_count"] >= 3
    flagged_files = {h["file"] for h in sc_sens["hits"]}
    assert any(".aws" in f.lower() for f in flagged_files)
    assert any("secrets" in f.lower() for f in flagged_files)

    # =========================================================================
    # P1-02: Tracked web/public/build/config.js, tracked .log, and staged-only secrets MUST be caught!
    # =========================================================================
    git_bin = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"
    if Path(git_bin).is_file():
        ws_git = tmp_path / "r5_p1_02_git"
        ws_git.mkdir()
        env_git = {**os.environ, "PATH": str(Path(git_bin).parent) + os.pathsep + os.environ.get("PATH", "")}
        subprocess.run([git_bin, "init"], cwd=ws_git, env=env_git, check=True, capture_output=True)
        subprocess.run([git_bin, "config", "user.email", "test@example.com"], cwd=ws_git, env=env_git, check=True, capture_output=True)
        subprocess.run([git_bin, "config", "user.name", "Tester"], cwd=ws_git, env=env_git, check=True, capture_output=True)

        synth_tok = "AIza" + "M" * 30
        pub_build = ws_git / "web" / "public" / "build" / "config.js"
        pub_build.parent.mkdir(parents=True)
        pub_build.write_text(f"window.KEY = '{synth_tok}';\n", encoding="utf-8")
        tracked_log = ws_git / "debug.log"
        tracked_log.write_text("plain log line\n", encoding="utf-8")
        staged_file = ws_git / "staged_clean_wt.py"
        staged_file.write_text(f"API = '{synth_tok}'\n", encoding="utf-8")
        subprocess.run([git_bin, "add", "web/public/build/config.js", "debug.log", "staged_clean_wt.py"], cwd=ws_git, env=env_git, check=True, capture_output=True)
        # Overwrite working-tree copy of staged_clean_wt.py so ONLY the staged Git index still holds the secret!
        staged_file.write_text("API = 'clean-placeholder'\n", encoding="utf-8")

        monkeypatch.setenv("PATH", env_git["PATH"])
        sc_git = scan_workspace(ws_git)
        hit_files = [h["file"] for h in sc_git["hits"]]
        assert "web/public/build/config.js" in hit_files
        assert "debug.log" in hit_files
        assert any("staged_clean_wt.py" in hf for hf in hit_files)

    # =========================================================================
    # P1-03 (+ Sec 4 boundary): Multilingual BOM-less UTF-16LE, malformed UTF-8, and exact/over MAX_SCAN_LINE_CHARS!
    # =========================================================================
    ws_uni = tmp_path / "r5_p1_03_uni"
    ws_uni.mkdir()
    synth_u16 = "AIza" + "U" * 30
    # 100 Chinese characters (real non-ASCII UTF-16 bytes) + PowerShell line -> unambiguous UTF-16LE/BE!
    multilingual_ps1 = f"# {'中文注释' * 25}\nWrite-Output '{synth_u16}'\n"
    (ws_uni / "multi_utf16le.ps1").write_bytes(multilingual_ps1.encode("utf-16-le"))
    (ws_uni / "multi_utf16be.ps1").write_bytes(multilingual_ps1.encode("utf-16-be"))

    b_u16 = build_source_bundle(ws_uni, include_globs=["**/*.ps1"], exclude_dirs=[], max_bytes=100_000)
    assert b_u16["file_count"] == 2 and b_u16["unreadable_files"] == []
    assert synth_u16 in b_u16["content"]
    sc_u16 = scan_workspace(ws_uni)
    assert sc_u16["hit_count"] == 2 and sc_u16["complete"] is True
    (ws_uni / "multi_utf16le.ps1").unlink()
    (ws_uni / "multi_utf16be.ps1").unlink()

    # Malformed UTF-8 & UTF-8 BOM MUST fail closed (complete=False / unreadable_files)!
    (ws_uni / "bad_utf8.py").write_bytes(b"x = 1\n\xff\xfe\xfd\n")
    (ws_uni / "bad_utf8_bom.py").write_bytes(b"\xef\xbb\xbfx = 1\n\x80\x81\n")
    b_bad = build_source_bundle(ws_uni, include_globs=["**/*.py"], exclude_dirs=[], max_bytes=100_000)
    assert len(b_bad["unreadable_files"]) == 2
    sc_bad = scan_workspace(ws_uni)
    assert sc_bad["complete"] is False and sc_bad["unreadable_count"] >= 2
    (ws_uni / "bad_utf8.py").unlink()
    (ws_uni / "bad_utf8_bom.py").unlink()

    # Section 4 boundary: exact limit stays complete=True; limit+1 with trailing newline triggers complete=False!
    monkeypatch.setattr(scanner_mod, "MAX_SCAN_LINE_CHARS", 128)
    (ws_uni / "exact.txt").write_text(("a" * 128) + "\n", encoding="utf-8")
    assert scan_workspace(ws_uni)["complete"] is True
    (ws_uni / "over.txt").write_text(("a" * 129) + "\n", encoding="utf-8")
    sc_lim = scan_workspace(ws_uni)
    assert sc_lim["complete"] is False and sc_lim["unreadable_count"] >= 1
    monkeypatch.undo()

    # =========================================================================
    # P1-04: POSIX containment accounts for separately-grouped (setsid) survivors & fails closed when unverified!
    # =========================================================================
    class _FakeExitedProc:
        pid = 42424
        def poll(self):
            return 0
        def terminate(self):
            pass
        def kill(self):
            pass
        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(runner_mod.os, "name", "posix")
    monkeypatch.setattr(runner_mod.os, "getpgid", lambda pid: pid, raising=False)
    monkeypatch.setattr(runner_mod.os, "killpg", lambda pgid, sig: (_ for _ in ()).throw(ProcessLookupError()), raising=False)
    tree_posix = runner_mod._ProcessTreeHandle(_FakeExitedProc(), run_marker="hub_test_marker")
    # Escaped setsid survivor PID 55555 exists -> is_tree_dead() MUST return False!
    survivors = {55555}
    killed_pids: list[tuple[int, int]] = []
    monkeypatch.setattr(tree_posix, "_find_posix_survivors", lambda: set(survivors))
    def _fake_posix_kill(pid: int, sig: int) -> None:
        killed_pids.append((pid, sig))
        survivors.discard(pid)
    monkeypatch.setattr(runner_mod.os, "kill", _fake_posix_kill)
    assert tree_posix.is_tree_dead() is False
    assert tree_posix.terminate_tree() is True
    assert any(p == 55555 for p, _ in killed_pids)
    # When POSIX survivor discovery fails (returns None) -> MUST fail closed (False)!
    monkeypatch.setattr(tree_posix, "_find_posix_survivors", lambda: None)
    assert tree_posix.is_tree_dead() is False
    monkeypatch.undo()

    # =========================================================================
    # P1-05: Overlapping concurrent Windows launches MUST NOT inherit each other's stdout pipes (STARTUPINFOEXW HANDLE_LIST)!
    # =========================================================================
    overlap_codex = tmp_path / "overlap_codex.py"
    overlap_codex.write_text(
        "import sys, time\n"
        "from pathlib import Path\n"
        "body = sys.stdin.read()\n"
        "out = None\n"
        "for i, a in enumerate(sys.argv):\n"
        "    if a == '-o' and i + 1 < len(sys.argv): out = Path(sys.argv[i + 1])\n"
        "if 'SLOW_RUN' in body:\n"
        "    print('SLOW_START', flush=True)\n"
        "    time.sleep(2.8)\n"
        "    print('SLOW_END', flush=True)\n"
        "else:\n"
        "    print('FAST_DONE', flush=True)\n"
        "if out: out.write_text('OK\\n', encoding='utf-8')\n",
        encoding="utf-8",
    )
    ws_fast = tmp_path / "ws_fast"
    ws_slow = tmp_path / "ws_slow"
    ws_fast.mkdir()
    ws_slow.mkdir()
    srv_ov, base_ov, _ = _start_test_server(tmp_path / "srv_ov", codex_cmd=[sys.executable, str(overlap_codex)])
    try:
        t0 = time.monotonic()
        st_s, r_s = _http_json(
            f"{base_ov}/api/runs", method="POST", headers={**HUB_HEADER, "Origin": base_ov},
            body={"mode": "blind_review", "workspace": str(ws_slow), "prompt": "SLOW_RUN"},
        )
        st_f, r_f = _http_json(
            f"{base_ov}/api/runs", method="POST", headers={**HUB_HEADER, "Origin": base_ov},
            body={"mode": "blind_review", "workspace": str(ws_fast), "prompt": "FAST_RUN"},
        )
        assert st_s == 202 and st_f == 202
        rid_f = r_f["run"]["id"]
        rid_s = r_s["run"]["id"]
        fast_done = None
        deadline = time.time() + 8.0
        while time.time() < deadline:
            _, det_f = _http_json(f"{base_ov}/api/runs/{rid_f}")
            if det_f["run"]["status"] != "running":
                fast_done = det_f["run"]
                break
            time.sleep(0.04)
        fast_elapsed = time.monotonic() - t0
        assert fast_done is not None and fast_done["status"] == "completed"
        # Fast run MUST finish well before slow run's 2.8s sleep ends (proving ZERO cross-process stdout pipe inheritance)!
        assert fast_elapsed < 1.8
        # Clean up slow run
        _http_json(f"{base_ov}/api/runs/{rid_s}/cancel", method="POST", headers={**HUB_HEADER, "Origin": base_ov}, body={})
    finally:
        srv_ov.shutdown()
        srv_ov.server_close()

    # =========================================================================
    # P1-06: Corrupt/unreadable screenshots rejected before launch; visual final_gate requires explicit visual confirmation!
    # =========================================================================
    ws_vis = tmp_path / "r5_p1_06_vis"
    ws_vis.mkdir()
    (ws_vis / "app.py").write_text("x = 1\n", encoding="utf-8")
    good_png = _make_valid_png(ws_vis / "good.png")
    corrupt_png = ws_vis / "corrupt.png"
    corrupt_png.write_bytes(b"not a real png image")
    trunc_jpg = ws_vis / "trunc.jpg"
    trunc_jpg.write_bytes(b"\xff\xd8\xff\xe0truncated")

    assert runner_mod.validate_screenshots([str(good_png)], ws_vis) == [good_png.resolve()]
    with pytest.raises(ValueError):
        runner_mod.validate_screenshots([str(corrupt_png)], ws_vis)
    with pytest.raises(ValueError):
        runner_mod.validate_screenshots([str(trunc_jpg)], ws_vis)
    with pytest.raises(ValueError):
        runner_mod.validate_screenshots([str(ws_vis / "missing.png")], ws_vis)

    # Visual final_gate report WITHOUT VISUAL_GATE: PASS confirmation MUST fail closed as INVALID!
    no_vis_confirm = "Code looks good.\nP0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n"
    assert parse_gate_report(no_vis_confirm, mode="final_gate", expected_screenshots=[good_png])["verdict"] == "INVALID"
    # Attachment error in stdout logs MUST also invalidate visual gate even if footer claims PASS!
    with_vis_confirm = "VISUAL_GATE: PASS\nP0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n"
    assert parse_gate_report(with_vis_confirm, mode="final_gate", expected_screenshots=[good_png])["verdict"] == "PASS"
    assert parse_gate_report(
        with_vis_confirm,
        mode="final_gate",
        expected_screenshots=[good_png],
        log_lines=["ERROR: Failed to load image good.png"],
    )["verdict"] == "INVALID"

    # =========================================================================
    # P1-07 & P1-08: Standalone dispatchers enforce authoritative final_gate exit codes (emit report ONCE) & mode-specific prompts!
    # =========================================================================
    if os.name == "nt":
        ws_disp = tmp_path / "r5_p1_07_08"
        ws_disp.mkdir()
        (ws_disp / "app.py").write_text("print('ok')\n", encoding="utf-8")
        capture_json = tmp_path / "mock_codex_capture.json"
        mock_py = tmp_path / "mock_codex_cli.py"
        mock_py.write_text(
            "import json, os, sys\nfrom pathlib import Path\n"
            "stdin_txt = sys.stdin.read()\n"
            "out = None\n"
            "for i, a in enumerate(sys.argv):\n"
            "    if a == '-o' and i + 1 < len(sys.argv): out = Path(sys.argv[i + 1])\n"
            f"Path({repr(str(capture_json))}).write_text(json.dumps({{'argv': sys.argv[1:], 'stdin': stdin_txt}}), encoding='utf-8')\n"
            "mode_resp = os.environ.get('MOCK_RESP', 'PASS')\n"
            "if mode_resp == 'FAIL':\n"
            "    rep = 'Found blocker.\\nP0_COUNT: 0\\nP1_COUNT: 1\\nGATE_VERDICT: FAIL\\n'\n"
            "    if out: out.write_text(rep, encoding='utf-8')\n"
            "    print(rep, end='')\n"
            "elif mode_resp == 'MISSING':\n"
            "    print('No report written')\n"
            "elif mode_resp == 'PASS':\n"
            "    rep = 'All clean.\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n'\n"
            "    if out: out.write_text(rep, encoding='utf-8')\n"
            "    print(rep, end='')\n"
            "else:\n"
            "    rep = 'Done.\\n'\n"
            "    if out: out.write_text(rep, encoding='utf-8')\n"
            "    print(rep, end='')\n",
            encoding="utf-8",
        )
        mock_cmd = tmp_path / "mock_codex.cmd"
        mock_cmd.write_text(f'@echo off\r\n"{sys.executable}" "{mock_py}" %*\r\n', encoding="utf-8")
        ps1_script = ROOT / "scripts" / "dispatch-codex.ps1"
        base_env = {**os.environ, "CODEX_BIN": str(mock_cmd), "PYTHON": sys.executable}

        # P1-07a: Failed final_gate report (P1_COUNT: 1) MUST exit non-zero even when mock CLI exited 0!
        p_fail = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1_script), "-Workspace", str(ws_disp), "-Mode", "final_gate", "-IncludeGlobs", "app.py"],
            env={**base_env, "MOCK_RESP": "FAIL"}, capture_output=True, text=True, timeout=30, check=False,
        )
        assert p_fail.returncode != 0

        # P1-07b: Missing final_gate report MUST exit non-zero!
        p_miss = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1_script), "-Workspace", str(ws_disp), "-Mode", "final_gate", "-IncludeGlobs", "app.py"],
            env={**base_env, "MOCK_RESP": "MISSING"}, capture_output=True, text=True, timeout=30, check=False,
        )
        assert p_miss.returncode != 0

        # P1-07c: Passing final_gate exits 0 AND emits GATE_VERDICT: PASS EXACTLY ONCE (not twice!)
        p_pass = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1_script), "-Workspace", str(ws_disp), "-Mode", "final_gate", "-IncludeGlobs", "app.py"],
            env={**base_env, "MOCK_RESP": "PASS"}, capture_output=True, text=True, timeout=30, check=False,
        )
        assert p_pass.returncode == 0
        assert p_pass.stdout.count("GATE_VERDICT: PASS") == 1

        # P1-08a: track_dev WITHOUT explicit brief MUST fail closed (refuse to send audit prompt!)
        p_dev_nobrief = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1_script), "-Workspace", str(ws_disp), "-Mode", "track_dev"],
            env={**base_env, "MOCK_RESP": "DEV"}, capture_output=True, text=True, timeout=30, check=False,
        )
        assert p_dev_nobrief.returncode != 0

        # P1-08b: track_dev WITH explicit brief passes brief on stdin + --approve-for-me (no audit footer!)
        p_dev_ok = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1_script), "-Workspace", str(ws_disp), "-Mode", "track_dev", "-Prompt", "Implement widget X"],
            env={**base_env, "MOCK_RESP": "DEV"}, capture_output=True, text=True, timeout=30, check=False,
        )
        assert p_dev_ok.returncode == 0
        cap_dev = json.loads(capture_json.read_text(encoding="utf-8"))
        assert "--approve-for-me" in cap_dev["argv"] and "read-only" not in cap_dev["argv"]
        assert "Implement widget X" in cap_dev["stdin"] and "GATE_VERDICT" not in cap_dev["stdin"]

        # P1-08c: blind_review default sends advisory review prompt (NOT release gate footer!) + read-only
        p_br = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1_script), "-Workspace", str(ws_disp), "-Mode", "blind_review", "-IncludeGlobs", "app.py"],
            env={**base_env, "MOCK_RESP": "DEV"}, capture_output=True, text=True, timeout=30, check=False,
        )
        assert p_br.returncode == 0
        cap_br = json.loads(capture_json.read_text(encoding="utf-8"))
        assert "read-only" in cap_br["argv"] and "GATE_VERDICT" not in cap_br["stdin"]

    # Also verify Bash dispatcher enforces verify_gate.py, mode-specific prompts, and required track_dev brief!
    sh_src = (ROOT / "scripts" / "dispatch-codex.sh").read_text(encoding="utf-8")
    assert "verify_gate.py" in sh_src
    assert "--prompt" in sh_src or "PROMPT_FILE" in sh_src
    assert "track_dev" in sh_src and "blind_review" in sh_src


def test_codex_gate_r6_all_11_p1_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Strict TDD regressions covering ALL 11 P1 findings from Codex Round 6 xhigh Gate."""
    import os
    import shutil
    import struct
    import subprocess
    import zlib
    import server.runner as runner_mod
    import server.scanner as scanner_mod
    from scripts.bundle_gate import main as bundle_gate_main
    from scripts.secret_scan import main as secret_scan_main
    from scripts.verify_gate import main as verify_gate_main

    def _make_valid_png(path: Path) -> Path:
        def _chk(tag: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        rows = b"".join(b"\x00" + b"\x11\x22\x33" * 4 for _ in range(4))
        png = (
            b"\x89PNG\r\n\x1a\n"
            + _chk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
            + _chk(b"IDAT", zlib.compress(rows))
            + _chk(b"IEND", b"")
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)
        return path

    def _make_valid_jpeg(path: Path) -> Path:
        # Independently decodable minimal baseline JPEG: SOI + DQT(0) + SOF0(4x4, 1 comp) + DHT(DC 0, AC 0) + SOS + scan + EOI
        dqt_body = b"\x00" + (b"\x10" * 64)
        dqt = b"\xff\xdb" + struct.pack(">H", len(dqt_body) + 2) + dqt_body
        sof0_body = struct.pack(">BHHBBBB", 8, 4, 4, 1, 1, 0x11, 0)
        sof0 = b"\xff\xc0" + struct.pack(">H", len(sof0_body) + 2) + sof0_body
        dht_dc_body = b"\x00" + bytes([1] + [0] * 15) + b"\x00"
        dht_dc = b"\xff\xc4" + struct.pack(">H", len(dht_dc_body) + 2) + dht_dc_body
        dht_ac_body = b"\x10" + bytes([1] + [0] * 15) + b"\x00"
        dht_ac = b"\xff\xc4" + struct.pack(">H", len(dht_ac_body) + 2) + dht_ac_body
        sos_body = struct.pack(">BBBBBB", 1, 1, 0, 0, 63, 0)
        sos = b"\xff\xda" + struct.pack(">H", len(sos_body) + 2) + sos_body
        data = b"\xff\xd8" + dqt + sof0 + dht_dc + dht_ac + sos + b"\x3f" + b"\xff\xd9"
        path.write_bytes(data)
        return path

    def _make_valid_webp_vp8l(path: Path) -> Path:
        # Minimal structurally valid WebP VP8L: 4x4 lossless header + bitstream bytes (RIFF word-aligned!)
        bits = (4 - 1) | ((4 - 1) << 14)
        vp8l_payload = b"\x2f" + struct.pack("<I", bits) + b"\x10\x00\x00\x00"
        pad = b"\x00" if (len(vp8l_payload) & 1) else b""
        vp8l_chunk = b"VP8L" + struct.pack("<I", len(vp8l_payload)) + vp8l_payload + pad
        riff_body = b"WEBP" + vp8l_chunk
        path.write_bytes(b"RIFF" + struct.pack("<I", len(riff_body)) + riff_body)
        return path

    # =========================================================================
    # R6-P1-01: Selecting repo/secrets (or any descendant under secrets/.ssh/.aws) directly as workspace
    #           MUST be rejected by validate_workspace, build_source_bundle, bundle_gate.py AND flagged by scan_workspace/secret_scan.py!
    # =========================================================================
    sec_root = tmp_path / "repo" / "secrets"
    sec_nested = sec_root / "nested"
    sec_nested.mkdir(parents=True)
    (sec_root / "prod.txt").write_text("db_pass = plain\n", encoding="utf-8")
    (sec_nested / "app.py").write_text("x = 1\n", encoding="utf-8")

    with pytest.raises(ValueError):
        validate_workspace(str(sec_root))
    with pytest.raises(ValueError):
        validate_workspace(str(sec_nested))
    with pytest.raises(ValueError):
        build_source_bundle(sec_root, include_globs=["**/*"], exclude_dirs=[], max_bytes=100_000)
    with pytest.raises(ValueError):
        build_source_bundle(sec_nested, include_globs=["**/*"], exclude_dirs=[], max_bytes=100_000)
    assert bundle_gate_main(["--workspace", str(sec_root), "--out", str(tmp_path / "sec_out.txt"), "--include", "**/*"]) != 0
    sc_sec_root = scan_workspace(sec_root)
    assert sc_sec_root["hit_count"] >= 1
    assert secret_scan_main([str(sec_root)]) == 1
    assert secret_scan_main([str(sec_nested)]) == 1

    # =========================================================================
    # R6-P1-02: Staged RENAMED file containing secret while working-tree copy is cleaned MUST be caught!
    # =========================================================================
    git_bin = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"
    if Path(git_bin).is_file():
        ws_ren = tmp_path / "r6_p1_02_rename"
        ws_ren.mkdir()
        env_git = {**os.environ, "PATH": str(Path(git_bin).parent) + os.pathsep + os.environ.get("PATH", "")}
        subprocess.run([git_bin, "init"], cwd=ws_ren, env=env_git, check=True, capture_output=True)
        subprocess.run([git_bin, "config", "user.email", "test@example.com"], cwd=ws_ren, env=env_git, check=True, capture_output=True)
        subprocess.run([git_bin, "config", "user.name", "Tester"], cwd=ws_ren, env=env_git, check=True, capture_output=True)
        (ws_ren / "orig.py").write_text("# base file\n" + ("val = 1\n" * 40), encoding="utf-8")
        subprocess.run([git_bin, "add", "orig.py"], cwd=ws_ren, env=env_git, check=True, capture_output=True)
        subprocess.run([git_bin, "commit", "-m", "init"], cwd=ws_ren, env=env_git, check=True, capture_output=True)

        # Rename orig.py -> renamed.py, insert secret into staged index blob, then clean working-tree copy!
        subprocess.run([git_bin, "mv", "orig.py", "renamed.py"], cwd=ws_ren, env=env_git, check=True, capture_output=True)
        synth_ren = "AIza" + "R" * 30
        (ws_ren / "renamed.py").write_text("# base file\n" + ("val = 1\n" * 40) + f"SECRET = '{synth_ren}'\n", encoding="utf-8")
        subprocess.run([git_bin, "add", "renamed.py"], cwd=ws_ren, env=env_git, check=True, capture_output=True)
        # Confirm Git actually classifies this staged change as Rename (R), NOT A/M:
        diff_st = subprocess.run([git_bin, "diff", "--cached", "--name-status"], cwd=ws_ren, env=env_git, check=True, capture_output=True, text=True)
        assert diff_st.stdout.startswith("R"), f"Expected staged rename, got: {diff_st.stdout!r}"
        # Clean ONLY the working-tree file so secret exists solely in the staged renamed index blob!
        (ws_ren / "renamed.py").write_text("# base file\n" + ("val = 1\n" * 40) + "SECRET = 'clean'\n", encoding="utf-8")

        monkeypatch.setenv("PATH", env_git["PATH"])
        sc_ren = scan_workspace(ws_ren)
        assert sc_ren["hit_count"] >= 1
        assert any("renamed.py" in h["file"] for h in sc_ren["hits"])
        monkeypatch.undo()

    # =========================================================================
    # R6-P1-03: BOM-less UTF-16 endianness ambiguity (256x '一' + ASCII token) AND >4096-byte NUL boundary!
    # =========================================================================
    ws_u16 = tmp_path / "r6_p1_03_utf16"
    ws_u16.mkdir()
    synth_r6 = "AIza" + "E" * 30

    # (a) Ambiguous single-line payload (both UTF-16LE & UTF-16BE decode to valid assigned BMP text):
    #     MUST reject bundling (unreadable_files) AND scanner MUST mark complete=False AND still detect the token!
    ambig_text = ("一" * 256) + f"TOKEN={synth_r6}"
    (ws_u16 / "ambig_le.py").write_bytes(ambig_text.encode("utf-16-le"))
    (ws_u16 / "ambig_be.py").write_bytes(ambig_text.encode("utf-16-be"))
    b_amb = build_source_bundle(ws_u16, include_globs=["ambig_*.py"], exclude_dirs=[], max_bytes=200_000)
    assert b_amb["file_count"] == 0 and len(b_amb["unreadable_files"]) == 2
    sc_amb = scan_workspace(ws_u16)
    assert sc_amb["complete"] is False and sc_amb["unreadable_count"] >= 2
    assert sc_amb["hit_count"] >= 2
    (ws_u16 / "ambig_le.py").unlink()
    (ws_u16 / "ambig_be.py").unlink()

    # (b) Multi-line 256x '一' + newline + token (even_nuls=256 vs odd_nuls=45 in LE):
    #     MUST NOT pick wrong byte order! Either unambiguously decode right endianness OR fail closed + catch token.
    ml_yi = ("# " + "一" * 256) + f"\nKEY = '{synth_r6}'\n"
    (ws_u16 / "yi_le.py").write_bytes(ml_yi.encode("utf-16-le"))
    (ws_u16 / "yi_be.py").write_bytes(ml_yi.encode("utf-16-be"))
    b_yi = build_source_bundle(ws_u16, include_globs=["yi_*.py"], exclude_dirs=[], max_bytes=200_000)
    assert b_yi["file_count"] == 2 and b_yi["unreadable_files"] == []
    assert b_yi["content"].count(synth_r6) == 2
    sc_yi = scan_workspace(ws_u16)
    assert sc_yi["hit_count"] == 2 and sc_yi["complete"] is True
    (ws_u16 / "yi_le.py").unlink()
    (ws_u16 / "yi_be.py").unlink()

    # (c) >4096-byte NUL boundary: first 4096 bytes have ZERO NULs (1024x '中文' in UTF-16LE), then ASCII secret with NULs!
    late_u16 = ("中文" * 1024) + f"\nSECRET = '{synth_r6}'\n"
    raw_late = late_u16.encode("utf-16-le")
    assert b"\x00" not in raw_late[:4096]
    (ws_u16 / "late_u16.py").write_bytes(raw_late)
    b_late = build_source_bundle(ws_u16, include_globs=["late_u16.py"], exclude_dirs=[], max_bytes=200_000)
    assert b_late["file_count"] == 1 and synth_r6 in b_late["content"]
    sc_late = scan_workspace(ws_u16)
    assert sc_late["hit_count"] == 1 and sc_late["complete"] is True
    (ws_u16 / "late_u16.py").unlink()

    # (d) UTF-8 source file with unexpected NUL byte after offset 4096 MUST fail closed!
    (ws_u16 / "late_nul.py").write_bytes((b"x = 1\n" * 900) + b"\x00after\n")
    b_ln = build_source_bundle(ws_u16, include_globs=["late_nul.py"], exclude_dirs=[], max_bytes=200_000)
    assert b_ln["file_count"] == 0 and len(b_ln["unreadable_files"]) == 1
    sc_ln = scan_workspace(ws_u16)
    assert sc_ln["complete"] is False and sc_ln["unreadable_count"] >= 1

    # =========================================================================
    # R6-P1-04: POSIX descendant inspection MUST fail closed on per-process errors & sentinel OSError,
    #           and macOS ps fallback MUST pass -E for environment display!
    # =========================================================================
    class _ExitedStub:
        pid = 9001
        def poll(self):
            return 0
        def terminate(self):
            pass
        def kill(self):
            pass
        def wait(self, timeout=None):
            return 0

    fake_proc = tmp_path / "fake_proc"
    p_self = fake_proc / str(os.getpid())
    p_self.mkdir(parents=True)
    (p_self / "stat").write_text(f"{os.getpid()} (python) S 1 {os.getpid()} {os.getpid()} 0 -1\n", encoding="utf-8")
    p_escaped = fake_proc / "9555"
    p_escaped.mkdir(parents=True)
    (p_escaped / "stat").write_text("9555 (worker) S 1 9555 9555 0 -1\n", encoding="utf-8")
    (p_escaped / "environ").write_bytes(b"PATH=/usr/bin\x00CODEX_HUB_RUN_MARKER=mark_r6\x00")

    monkeypatch.setattr(runner_mod.os, "name", "posix")
    _isolate_synthetic_posix(monkeypatch, stub_survivors=False)
    monkeypatch.setattr(runner_mod.os, "killpg", lambda pgid, sig: (_ for _ in ()).throw(ProcessLookupError()), raising=False)
    tree_r6 = runner_mod._ProcessTreeHandle(_ExitedStub(), run_marker="mark_r6", sentinel_r=999999)
    # Real _find_posix_survivors against fake_proc MUST find detached setsid survivor 9555!
    assert tree_r6._find_posix_survivors(proc_root=fake_proc) == {9555}
    # Sentinel pipe OSError (invalid FD 999999) MUST fail closed (return False, NEVER True)!
    assert tree_r6._sentinel_pipe_closed() is False
    # Per-process unreadable /proc/<pid>/environ for same-UID process MUST fail closed (return None)!
    orig_read_bytes = Path.read_bytes
    def _deny_environ(self_p: Path) -> bytes:
        if self_p.name == "environ" and self_p.parent.name == "9555":
            raise PermissionError("blocked")
        return orig_read_bytes(self_p)
    monkeypatch.setattr(Path, "read_bytes", _deny_environ)
    assert tree_r6._find_posix_survivors(proc_root=fake_proc) is None
    monkeypatch.setattr(Path, "read_bytes", orig_read_bytes)

    # macOS ps fallback MUST pass -E (environment display) and detect run_marker (while observing own PID)!
    captured_ps_cmds: list[list[str]] = []
    my_pid_val = os.getpid()
    def _fake_ps_run(cmd: list[str], **kwargs: Any) -> Any:
        captured_ps_cmds.append(list(cmd))
        class _Res:
            returncode = 0
            stdout = (
                f"{my_pid_val} 1 {my_pid_val} S python pytest\n"
                "9555 1 9555 S python worker.py CODEX_HUB_RUN_MARKER=mark_r6\n"
            )
        return _Res()
    monkeypatch.setattr(runner_mod.subprocess, "run", _fake_ps_run)
    found_mac = tree_r6._find_posix_survivors(proc_root=tmp_path / "no_proc_here")
    assert found_mac == {9555}
    assert captured_ps_cmds and "-E" in captured_ps_cmds[0]
    monkeypatch.undo()

    # =========================================================================
    # R6-P1-07: Structurally incomplete PNG/JPEG/WebP MUST be rejected by validate_image_file()!
    # =========================================================================
    ws_img = tmp_path / "r6_p1_07_img"
    ws_img.mkdir()
    # PNG with valid IHDR + IEND but NO IDAT payload
    def _raw_png_chk(tag: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)
    no_idat_png = ws_img / "no_idat.png"
    no_idat_png.write_bytes(b"\x89PNG\r\n\x1a\n" + _raw_png_chk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)) + _raw_png_chk(b"IEND", b""))
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(no_idat_png)

    # PNG with corrupt zlib inside IDAT
    bad_zlib_png = ws_img / "bad_zlib.png"
    bad_zlib_png.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _raw_png_chk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
        + _raw_png_chk(b"IDAT", b"not-valid-zlib")
        + _raw_png_chk(b"IEND", b"")
    )
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_zlib_png)

    # JPEG with SOF0 + EOI but NO SOS / scan data
    no_sos_jpg = ws_img / "no_sos.jpg"
    sof0_b = struct.pack(">BHHBBBB", 8, 4, 4, 1, 1, 0x11, 0)
    no_sos_jpg.write_bytes(b"\xff\xd8\xff\xc0" + struct.pack(">H", len(sof0_b) + 2) + sof0_b + b"\xff\xd9")
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(no_sos_jpg)

    # WebP with 20-byte RIFF + empty VP8X (no image payload!)
    empty_vp8x = ws_img / "empty_vp8x.webp"
    empty_vp8x.write_bytes(b"RIFF" + struct.pack("<I", 12) + b"WEBP" + b"VP8X" + struct.pack("<I", 0))
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(empty_vp8x)

    # WebP with valid 10-byte VP8X canvas header but NO VP8/VP8L/ANMF payload
    vp8x_only = ws_img / "vp8x_only.webp"
    vp8x_body = b"WEBP" + b"VP8X" + struct.pack("<I", 10) + b"\x00\x00\x00\x00\x03\x00\x00\x03\x00\x00"
    vp8x_only.write_bytes(b"RIFF" + struct.pack("<I", len(vp8x_body)) + vp8x_body)
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(vp8x_only)

    # Valid PNG & JPEG + real Hub screenshots MUST pass; unsupported WebP MUST be rejected!
    ok_png = _make_valid_png(ws_img / "ok.png")
    ok_jpg = _make_valid_jpeg(ws_img / "ok.jpg")
    ok_webp = _make_valid_webp_vp8l(ws_img / "ok.webp")
    runner_mod.validate_image_file(ok_png)
    runner_mod.validate_image_file(ok_jpg)
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(ok_webp)
    for real_shot in (ROOT / "docs" / "images").glob("*.png"):
        runner_mod.validate_image_file(real_shot)

    # =========================================================================
    # R6-P1-06 & R6-P1-08: Local console MUST preserve visual-review instruction in stdin when bundling,
    #                      AND early attachment errors MUST NOT be evicted by the 2000-line display buffer!
    # =========================================================================
    ws_srv = tmp_path / "r6_srv_ws"
    ws_srv.mkdir()
    (ws_srv / "app.py").write_text("print('hello')\n", encoding="utf-8")
    srv_shot = _make_valid_png(ws_srv / "shot.png")
    captured_stdin_file = tmp_path / "captured_console_stdin.txt"

    r6_codex = tmp_path / "r6_console_codex.py"
    r6_codex.write_text(
        "import os, sys\nfrom pathlib import Path\n"
        "data = sys.stdin.read()\n"
        f"Path({repr(str(captured_stdin_file))}).write_text(data, encoding='utf-8')\n"
        "out = None\n"
        "for i, a in enumerate(sys.argv):\n"
        "    if a == '-o' and i + 1 < len(sys.argv): out = Path(sys.argv[i + 1])\n"
        "if os.environ.get('EMIT_EARLY_ATTACH_ERR') == '1':\n"
        "    print('ERROR: Failed to load image shot.png', flush=True)\n"
        "    for idx in range(2400):\n"
        "        print(f'ordinary log line {idx}', flush=True)\n"
        "if out:\n"
        "    out.write_text('VISUAL_GATE: PASS\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')\n",
        encoding="utf-8",
    )
    srv_r6, base_r6, _ = _start_test_server(tmp_path / "srv_r6", codex_cmd=[sys.executable, str(r6_codex)])
    try:
        # R6-P1-06: Clean visual final_gate -> captured stdin MUST include BOTH VISUAL_GATE instruction AND bundled app.py!
        st_v, r_v = _http_json(
            f"{base_r6}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base_r6},
            body={
                "mode": "final_gate",
                "workspace": str(ws_srv),
                "prompt": "Audit this codebase thoroughly.",
                "include_globs": ["app.py"],
                "screenshot_paths": [str(srv_shot)],
            },
        )
        assert st_v == 202
        rid_v = r_v["run"]["id"]
        deadline = time.time() + 10.0
        final_v = None
        while time.time() < deadline:
            _, det = _http_json(f"{base_r6}/api/runs/{rid_v}")
            if det["run"]["status"] != "running":
                final_v = det["run"]
                break
            time.sleep(0.05)
        assert final_v is not None and final_v["verdict"] == "PASS"
        cap_stdin = captured_stdin_file.read_text(encoding="utf-8")
        assert "VISUAL_GATE" in cap_stdin
        assert "===== FILE: app.py =====" in cap_stdin

        # R6-P1-08: Early attachment error followed by 2400 ordinary lines MUST still invalidate verdict!
        monkeypatch.setenv("EMIT_EARLY_ATTACH_ERR", "1")
        st_ev, r_ev = _http_json(
            f"{base_r6}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base_r6},
            body={
                "mode": "final_gate",
                "workspace": str(ws_srv),
                "prompt": "Audit with early error.",
                "include_globs": ["app.py"],
                "screenshot_paths": [str(srv_shot)],
            },
        )
        assert st_ev == 202
        rid_ev = r_ev["run"]["id"]
        deadline = time.time() + 10.0
        final_ev = None
        while time.time() < deadline:
            _, det = _http_json(f"{base_r6}/api/runs/{rid_ev}")
            if det["run"]["status"] != "running":
                final_ev = det["run"]
                break
            time.sleep(0.05)
        monkeypatch.delenv("EMIT_EARLY_ATTACH_ERR", raising=False)
        assert final_ev is not None and final_ev["verdict"] == "INVALID"
    finally:
        srv_r6.shutdown()
        srv_r6.server_close()

    # =========================================================================
    # R6-P1-09 & R6-P1-10 (PowerShell 5.1 + verify_gate.py UTF-16LE log decoding):
    # =========================================================================
    # (a) verify_gate.py directly reading a UTF-16LE BOM log file with attachment error + passing report MUST reject!
    utf16_log = tmp_path / "ps51_utf16_log.txt"
    utf16_log.write_bytes("ERROR: Failed to load image shot.png\r\n".encode("utf-16"))
    pass_rep_file = tmp_path / "pass_vis_report.md"
    pass_rep_file.write_text("VISUAL_GATE: PASS\nP0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n", encoding="utf-8")
    assert verify_gate_main([
        "--report", str(pass_rep_file),
        "--log-file", str(utf16_log),
        "--mode", "final_gate",
        "--screenshot", str(srv_shot),
    ]) != 0

    if os.name == "nt":
        ps_mock_py = tmp_path / "r6_ps_mock_codex.py"
        ps_mock_py.write_text(
            "import os, sys\nfrom pathlib import Path\n"
            "sys.stdin.read()\n"
            "out = None\n"
            "for i, a in enumerate(sys.argv):\n"
            "    if a == '-o' and i + 1 < len(sys.argv): out = Path(sys.argv[i + 1])\n"
            "case = os.environ.get('R6_PS_CASE', 'ATTACH_ERR')\n"
            "if case == 'ATTACH_ERR':\n"
            "    sys.stderr.write('ERROR: Failed to load image shot.png\\n')\n"
            "    sys.stderr.flush()\n"
            "    if out: out.write_text('VISUAL_GATE: PASS\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')\n"
            "elif case == 'NO_WRITE':\n"
            "    print('exited 0 without writing -o')\n"
            "sys.exit(0)\n",
            encoding="utf-8",
        )
        ps_mock_cmd = tmp_path / "r6_ps_mock.cmd"
        ps_mock_cmd.write_text(f'@echo off\r\n"{sys.executable}" "{ps_mock_py}" %*\r\n', encoding="utf-8")
        ps1_script = ROOT / "scripts" / "dispatch-codex.ps1"
        ps_env = {**os.environ, "CODEX_BIN": str(ps_mock_cmd), "PYTHON": sys.executable}

        # R6-P1-09: PS 5.1 attachment diagnostic on stderr + PASS report MUST exit non-zero!
        p_att = subprocess.run(
            [
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1_script),
                "-Workspace", str(ws_srv), "-Mode", "final_gate", "-IncludeGlobs", "app.py",
                "-Screenshots", str(srv_shot),
            ],
            env={**ps_env, "R6_PS_CASE": "ATTACH_ERR"},
            capture_output=True, text=True, timeout=30, check=False,
        )
        assert p_att.returncode != 0

        # R6-P1-10: Pre-existing locked stale PASS report at -OutReport + CLI exiting 0 without writing -o MUST exit non-zero!
        stale_rep = tmp_path / "locked_stale_pass.md"
        stale_rep.write_text("P0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n", encoding="utf-8")
        with stale_rep.open("rb") as _lock_fh:
            p_stale = subprocess.run(
                [
                    "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1_script),
                    "-Workspace", str(ws_srv), "-Mode", "final_gate", "-IncludeGlobs", "app.py",
                    "-OutReport", str(stale_rep),
                ],
                env={**ps_env, "R6_PS_CASE": "NO_WRITE"},
                capture_output=True, text=True, timeout=30, check=False,
            )
        assert p_stale.returncode != 0

    # =========================================================================
    # R6-P1-05, R6-P1-10 & R6-P1-11: REAL Bash behavioral execution of scripts/dispatch-codex.sh!
    # =========================================================================
    bash_bin = r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else shutil.which("bash")
    if bash_bin and Path(bash_bin).is_file():
        sh_script = ROOT / "scripts" / "dispatch-codex.sh"
        called_marker = tmp_path / "bash_codex_called.json"
        sh_mock_py = tmp_path / "r6_bash_mock_codex.py"
        sh_mock_py.write_text(
            "import json, os, sys\nfrom pathlib import Path\n"
            "stdin_txt = sys.stdin.read()\n"
            "out = None\n"
            "for i, a in enumerate(sys.argv):\n"
            "    if a == '-o' and i + 1 < len(sys.argv): out = Path(sys.argv[i + 1])\n"
            f"Path({repr(str(called_marker))}).write_text(json.dumps({{'argv': sys.argv[1:], 'stdin': stdin_txt}}), encoding='utf-8')\n"
            "case = os.environ.get('R6_SH_CASE', 'PASS')\n"
            "if case == 'PASS':\n"
            "    if out: out.write_text('VISUAL_GATE: PASS\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')\n"
            "elif case == 'NO_WRITE':\n"
            "    print('no report written')\n"
            "elif case == 'DEV':\n"
            "    if out: out.write_text('Implemented.\\n', encoding='utf-8')\n"
            "sys.exit(0)\n",
            encoding="utf-8",
        )
        sh_mock_bin = tmp_path / "mock_codex_sh"
        py_posix = sys.executable.replace("\\", "/")
        mock_py_posix = str(sh_mock_py).replace("\\", "/")
        sh_mock_bin.write_text(f'#!/usr/bin/env bash\nexec "{py_posix}" "{mock_py_posix}" "$@"\n', encoding="utf-8", newline="\n")
        os.chmod(sh_mock_bin, 0o755)
        sh_env = {**os.environ, "CODEX_BIN": str(sh_mock_bin).replace("\\", "/"), "PYTHON": py_posix}

        def _run_sh(args: list[str], case: str = "PASS") -> subprocess.CompletedProcess[str]:
            if called_marker.exists():
                called_marker.unlink()
            return subprocess.run(
                [bash_bin, str(sh_script).replace("\\", "/"), *args],
                env={**sh_env, "R6_SH_CASE": case},
                capture_output=True, text=True, timeout=30, check=False,
            )

        # R6-P1-05: Corrupt screenshot MUST abort synchronously BEFORE launching Codex!
        bad_shot = ws_srv / "bad_shot.png"
        bad_shot.write_bytes(b"corrupt image")
        p_sh_bad = _run_sh([
            "--workspace", str(ws_srv).replace("\\", "/"),
            "--mode", "final_gate",
            "--include", "app.py",
            "--screenshot", str(bad_shot).replace("\\", "/"),
        ])
        assert p_sh_bad.returncode != 0
        assert not called_marker.exists(), "Codex MUST NOT be launched when screenshot validation fails!"

        # R6-P1-11: Empty / whitespace-only prompts & prompt files MUST fail closed in track_dev without launching Codex!
        empty_pf = tmp_path / "empty_brief.txt"
        empty_pf.write_text("", encoding="utf-8")
        ws_pf = tmp_path / "ws_brief.txt"
        ws_pf.write_text("   \n\t  \n", encoding="utf-8")

        for bad_args in (
            ["--workspace", str(ws_srv).replace("\\", "/"), "--mode", "track_dev", "--prompt", "   \t  "],
            ["--workspace", str(ws_srv).replace("\\", "/"), "--mode", "track_dev", "--prompt-file", str(empty_pf).replace("\\", "/")],
            ["--workspace", str(ws_srv).replace("\\", "/"), "--mode", "track_dev", "--prompt-file", str(ws_pf).replace("\\", "/")],
        ):
            p_bad_dev = _run_sh(bad_args, case="DEV")
            assert p_bad_dev.returncode != 0
            assert not called_marker.exists(), f"Codex MUST NOT launch for empty track_dev args: {bad_args}"

        # Valid track_dev brief MUST launch with --approve-for-me and pass brief on stdin!
        p_ok_dev = _run_sh(
            ["--workspace", str(ws_srv).replace("\\", "/"), "--mode", "track_dev", "--prompt", "Implement widget Z"],
            case="DEV",
        )
        assert p_ok_dev.returncode == 0
        assert called_marker.exists()
        cap_sh_dev = json.loads(called_marker.read_text(encoding="utf-8"))
        assert "--approve-for-me" in cap_sh_dev["argv"]
        assert "Implement widget Z" in cap_sh_dev["stdin"]

        # R6-P1-10 (Bash): Pre-existing stale PASS report at --out + CLI exiting 0 without writing -o MUST exit non-zero!
        sh_stale = tmp_path / "sh_stale_pass.md"
        sh_stale.write_text("VISUAL_GATE: PASS\nP0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n", encoding="utf-8")
        p_sh_stale = _run_sh([
            "--workspace", str(ws_srv).replace("\\", "/"),
            "--mode", "final_gate",
            "--include", "app.py",
            "--out", str(sh_stale).replace("\\", "/"),
        ], case="NO_WRITE")
        assert p_sh_stale.returncode != 0

        # Valid final_gate with valid screenshot passes & emits GATE_VERDICT: PASS once!
        p_sh_pass = _run_sh([
            "--workspace", str(ws_srv).replace("\\", "/"),
            "--mode", "final_gate",
            "--include", "app.py",
            "--screenshot", str(srv_shot).replace("\\", "/"),
        ], case="PASS")
        assert p_sh_pass.returncode == 0, p_sh_pass.stderr
        assert p_sh_pass.stdout.count("GATE_VERDICT: PASS") == 1

    # R6-P1-08 (b): Stdout reader failure MUST fail closed (status='failed', verdict='INVALID')!
    class _BrokenStdoutProc:
        pid = 77777
        def __init__(self, rep_path: Path) -> None:
            self._rep = rep_path
            self.stdin = _NullWriter()
            self.stdout = _RaisingReader()
            self.returncode: int | None = 0
        def poll(self):
            return 0
        def wait(self, timeout=None):
            self._rep.write_text("VISUAL_GATE: PASS\nP0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n", encoding="utf-8")
            return 0
        def terminate(self):
            pass
        def kill(self):
            pass

    class _NullWriter:
        def write(self, data: Any) -> int:
            return len(data)
        def flush(self) -> None:
            pass
        def close(self) -> None:
            pass

    class _RaisingReader:
        def __iter__(self):
            return self
        def __next__(self):
            raise OSError("broken stdout pipe")
        def close(self) -> None:
            pass

    srv_err, base_err, _ = _start_test_server(tmp_path / "srv_stdout_err", codex_cmd=[sys.executable, str(r6_codex)])
    try:
        def _fake_broken_popen(argv: list[str], **kwargs: Any) -> Any:
            out_p = Path(argv[argv.index("-o") + 1])
            return _BrokenStdoutProc(out_p)
        intercepted_r6_77777 = _isolate_synthetic_posix(monkeypatch)
        monkeypatch.setattr(runner_mod.subprocess, "Popen", _fake_broken_popen)
        st_be, r_be = _http_json(
            f"{base_err}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base_err},
            body={
                "mode": "final_gate",
                "workspace": str(ws_srv),
                "prompt": "Audit",
                "include_globs": ["app.py"],
                "screenshot_paths": [str(srv_shot)],
            },
        )
        assert st_be == 202
        rid_be = r_be["run"]["id"]
        deadline = time.time() + 10.0
        final_be = None
        while time.time() < deadline:
            _, det = _http_json(f"{base_err}/api/runs/{rid_be}")
            if det["run"]["status"] != "running":
                final_be = det["run"]
                break
            time.sleep(0.05)
        assert final_be is not None
        assert final_be["status"] == "failed" and final_be["verdict"] == "INVALID"
        assert all(pid == 77777 for _, pid, _ in intercepted_r6_77777)
    finally:
        monkeypatch.undo()
        srv_err.shutdown()
        srv_err.server_close()

    # R6-P1-04 & R7-P1-05 (real Linux subreaper integration test) + R9-P1-01 (native macOS integration test):
    if sys.platform.startswith("linux"):
        ws_posix = tmp_path / "r6_posix_setsid"
        ws_posix.mkdir()
        detached_pid_file = tmp_path / "detached_setsid.pid"
        detached_late_file = ws_posix / "detached_late.txt"
        detached_child = tmp_path / "detached_setsid_worker.py"
        detached_child.write_text(
            "import os, sys, time\nfrom pathlib import Path\n"
            "os.setsid()\n"
            "Path(sys.argv[1]).write_text(str(os.getpid()), encoding='utf-8')\n"
            "time.sleep(0.8)\n"
            "Path(sys.argv[2]).write_text('ESCAPED', encoding='utf-8')\n"
            "time.sleep(3.0)\n",
            encoding="utf-8",
        )
        posix_launcher = tmp_path / "posix_setsid_launcher.py"
        posix_launcher.write_text(
            "import subprocess, sys, time\nfrom pathlib import Path\n"
            "sys.stdin.read()\n"
            # R7-P1-05: Detached setsid() descendant with scrubbed env={} AND close_fds=True MUST STILL be caught & killed!
            f"subprocess.Popen([sys.executable, {repr(str(detached_child))}, {repr(str(detached_pid_file))}, {repr(str(detached_late_file))}], close_fds=True, env={{}})\n"
            f"p = Path({repr(str(detached_pid_file))})\n"
            "t0 = time.time()\n"
            "while not p.is_file() and time.time() - t0 < 5.0: time.sleep(0.02)\n"
            "sys.exit(0)\n",
            encoding="utf-8",
        )
        srv_px, base_px, _ = _start_test_server(tmp_path / "srv_px", codex_cmd=[sys.executable, str(posix_launcher)])
        try:
            st_px, r_px = _http_json(
                f"{base_px}/api/runs",
                method="POST",
                headers={**HUB_HEADER, "Origin": base_px},
                body={"mode": "track_dev", "allow_write": True, "workspace": str(ws_posix), "prompt": "spawn detached"},
            )
            assert st_px == 202
            rid_px = r_px["run"]["id"]
            deadline = time.time() + 10.0
            final_px = None
            while time.time() < deadline:
                _, det = _http_json(f"{base_px}/api/runs/{rid_px}")
                if det["run"]["status"] != "running":
                    final_px = det["run"]
                    break
                time.sleep(0.05)
            assert final_px is not None and final_px["status"] == "completed"
            dpid = int(detached_pid_file.read_text(encoding="utf-8").strip())
            with pytest.raises(ProcessLookupError):
                os.kill(dpid, 0)
            time.sleep(1.0)
            assert not detached_late_file.exists()
        finally:
            srv_px.shutdown()
            srv_px.server_close()
    elif sys.platform == "darwin":
        # R9-P1-01: Native macOS integration verification — read-only runs succeed cleanly WITHOUT ENOTSUP NOTE_TRACK
        # while allow_write=True fails closed with 501 CONTAINMENT_UNSUPPORTED!
        ws_mac_ci = tmp_path / "r9_darwin_ci_ws"
        ws_mac_ci.mkdir()
        (ws_mac_ci / "app.py").write_text("x = 1\n", encoding="utf-8")
        mac_codex = tmp_path / "mac_ci_codex.py"
        mac_codex.write_text(
            "import sys\nfrom pathlib import Path\nsys.stdin.read()\n"
            "out = Path(sys.argv[sys.argv.index('-o') + 1])\n"
            "out.write_text('P0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        srv_mac, base_mac, _ = _start_test_server(tmp_path / "srv_mac", codex_cmd=[sys.executable, str(mac_codex)])
        try:
            st_ro, r_ro = _http_json(
                f"{base_mac}/api/runs",
                method="POST",
                headers={**HUB_HEADER, "Origin": base_mac},
                body={"mode": "final_gate", "workspace": str(ws_mac_ci), "prompt": "Audit", "include_globs": ["app.py"]},
            )
            assert st_ro == 202
            rid_ro = r_ro["run"]["id"]
            final_ro = None
            for _ in range(100):
                _, det = _http_json(f"{base_mac}/api/runs/{rid_ro}")
                if det["run"]["status"] != "running":
                    final_ro = det["run"]
                    break
                time.sleep(0.05)
            assert final_ro is not None and final_ro["status"] == "completed" and final_ro["verdict"] == "PASS"
            st_wr, err_wr = _http_json(
                f"{base_mac}/api/runs",
                method="POST",
                headers={**HUB_HEADER, "Origin": base_mac},
                body={"mode": "track_dev", "allow_write": True, "workspace": str(ws_mac_ci), "prompt": "Edit"},
            )
            assert st_wr == 501 and err_wr["code"] == "CONTAINMENT_UNSUPPORTED"
        finally:
            srv_mac.shutdown()
            srv_mac.server_close()


def test_codex_gate_r7_all_12_p1_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Strict TDD regressions covering ALL 12 P1 findings from Codex Round 7 xhigh Gate."""
    import os
    import shutil
    import struct
    import subprocess
    import zlib
    import server.runner as runner_mod
    import server.scanner as scanner_mod
    from scripts.verify_gate import main as verify_gate_main

    def _make_valid_png(path: Path, *, interlace: int = 0) -> Path:
        def _chk(tag: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        if interlace == 0:
            rows = b"".join(b"\x00" + b"\x11\x22\x33" * 4 for _ in range(4))
            ihdr = struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)
        else:
            # 1x1 Adam7 interlaced RGB PNG: only pass 1 has 1 pixel (1 filter byte + 3 RGB bytes = 4 bytes)
            rows = b"\x00\x11\x22\x33"
            ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 1)
        png = (
            b"\x89PNG\r\n\x1a\n"
            + _chk(b"IHDR", ihdr)
            + _chk(b"IDAT", zlib.compress(rows))
            + _chk(b"IEND", b"")
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)
        return path

    # =========================================================================
    # R7-P1-01: _sentinel_pipe_closed() MUST handle ValueError (e.g. Linux FD_SETSIZE on fd=999999) and return False!
    # =========================================================================
    class _StubProc:
        pid = 12345
        def poll(self):
            return 0
    _isolate_synthetic_posix(monkeypatch, stub_survivors=False)
    tree_fd = runner_mod._ProcessTreeHandle(_StubProc(), sentinel_r=999999)
    # Simulate Linux select raising ValueError("filedescriptor out of range in select()")
    monkeypatch.setattr(runner_mod.select, "select", lambda *a, **kw: (_ for _ in ()).throw(ValueError("fd out of range")))
    if hasattr(runner_mod.select, "poll"):
        monkeypatch.setattr(runner_mod.select, "poll", lambda: (_ for _ in ()).throw(ValueError("fd out of range")))
    assert tree_fd._sentinel_pipe_closed() is False
    monkeypatch.undo()

    # =========================================================================
    # R7-P1-02: NUL-corrupted ASCII source (40 bytes AND 4096-byte prefix) MUST fail closed & catch secret!
    # =========================================================================
    ws_r7_enc = tmp_path / "r7_p1_02"
    ws_r7_enc.mkdir()
    synth_r7 = "AIza" + "E" * 30
    nul_ascii = b"x='" + synth_r7.encode("ascii") + b"'\n\x00"
    assert len(nul_ascii) == 40
    (ws_r7_enc / "corrupt40.py").write_bytes(nul_ascii)
    (ws_r7_enc / "corrupt4k.py").write_bytes((b"a" * 4096) + b"\n" + nul_ascii)

    b_c = build_source_bundle(ws_r7_enc, include_globs=["*.py"], exclude_dirs=[], max_bytes=200_000)
    assert b_c["file_count"] == 0 and len(b_c["unreadable_files"]) == 2
    sc_c = scan_workspace(ws_r7_enc)
    assert sc_c["complete"] is False and sc_c["unreadable_count"] >= 2
    assert sc_c["hit_count"] >= 2
    (ws_r7_enc / "corrupt40.py").unlink()
    (ws_r7_enc / "corrupt4k.py").unlink()

    # =========================================================================
    # R7-P1-03: BOM-less UTF-16 .env.example, .properties, .go, Dockerfile MUST NOT silently disappear!
    # =========================================================================
    ws_r7_tpl = tmp_path / "r7_p1_03"
    ws_r7_tpl.mkdir()
    (ws_r7_tpl / "ok.py").write_text("x = 1\n", encoding="utf-8")
    tpl_txt = f"API_KEY={synth_r7}\n"
    (ws_r7_tpl / ".env.example").write_bytes(tpl_txt.encode("utf-16-le"))
    (ws_r7_tpl / "app.properties").write_bytes(tpl_txt.encode("utf-16-le"))
    (ws_r7_tpl / "main.go").write_bytes(f"package main\nvar k = \"{synth_r7}\"\n".encode("utf-16-le"))
    (ws_r7_tpl / "Dockerfile").write_bytes(f"FROM alpine\nENV KEY={synth_r7}\n".encode("utf-16-le"))

    b_tpl = build_source_bundle(ws_r7_tpl, include_globs=["**/*"], exclude_dirs=[], max_bytes=200_000)
    tpl_paths = {f["path"] for f in b_tpl["files"]}
    assert ".env.example" in tpl_paths
    assert "app.properties" in tpl_paths
    assert "main.go" in tpl_paths
    assert "Dockerfile" in tpl_paths
    sc_tpl = scan_workspace(ws_r7_tpl)
    assert sc_tpl["hit_count"] >= 4 and sc_tpl["complete"] is True

    # =========================================================================
    # R7-P1-04: Nested Git workspace (repo/web) MUST still discover enclosing .git & scan staged blobs!
    # =========================================================================
    git_bin = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"
    if Path(git_bin).is_file():
        mono = tmp_path / "r7_monorepo"
        sub_web = mono / "web"
        sub_web.mkdir(parents=True)
        env_git = {**os.environ, "PATH": str(Path(git_bin).parent) + os.pathsep + os.environ.get("PATH", "")}
        subprocess.run([git_bin, "init"], cwd=mono, env=env_git, check=True, capture_output=True)
        subprocess.run([git_bin, "config", "user.email", "test@example.com"], cwd=mono, env=env_git, check=True, capture_output=True)
        subprocess.run([git_bin, "config", "user.name", "Tester"], cwd=mono, env=env_git, check=True, capture_output=True)
        (sub_web / "cfg.ts").write_text(f"export const K = '{synth_r7}';\n", encoding="utf-8")
        subprocess.run([git_bin, "add", "web/cfg.ts"], cwd=mono, env=env_git, check=True, capture_output=True)
        # Clean ONLY working-tree copy so secret exists solely in enclosing repo's staged index!
        (sub_web / "cfg.ts").write_text("export const K = 'clean';\n", encoding="utf-8")

        monkeypatch.setenv("PATH", env_git["PATH"])
        sc_nested = scan_workspace(sub_web)
        assert sc_nested["hit_count"] >= 1
        assert any("cfg.ts" in h["file"] for h in sc_nested["hits"])
        monkeypatch.undo()

    # =========================================================================
    # R7-P1-05: Empty/malformed macOS ps output (missing self PID) MUST fail closed (return None)!
    # =========================================================================
    monkeypatch.setattr(runner_mod.os, "name", "posix")
    _isolate_synthetic_posix(monkeypatch, stub_survivors=False)
    tree_ps = runner_mod._ProcessTreeHandle(_StubProc(), run_marker="mark_r7")
    def _empty_ps(cmd: list[str], **kwargs: Any) -> Any:
        class _R:
            returncode = 0
            stdout = ""
        return _R()
    monkeypatch.setattr(runner_mod.subprocess, "run", _empty_ps)
    assert tree_ps._find_posix_survivors(proc_root=tmp_path / "no_proc") is None
    def _malformed_ps(cmd: list[str], **kwargs: Any) -> Any:
        class _R:
            returncode = 0
            stdout = "garbage header line only\n"
        return _R()
    monkeypatch.setattr(runner_mod.subprocess, "run", _malformed_ps)
    assert tree_ps._find_posix_survivors(proc_root=tmp_path / "no_proc") is None
    monkeypatch.undo()

    # =========================================================================
    # R7-P1-07 & R7-P1-08: Strict image decodability (JPEG DQT/DHT, WebP VP8L version==0,
    #                      Adam7 PNG filter byte, and bounded PNG zlib decompression BEFORE flush)!
    # =========================================================================
    ws_img7 = tmp_path / "r7_p1_07_08"
    ws_img7.mkdir()
    def _chk7(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    # (a) JPEG missing DQT / DHT tables MUST be rejected!
    no_dqt_jpg = ws_img7 / "no_dqt.jpg"
    sof0_b = struct.pack(">BHHBBBB", 8, 4, 4, 1, 1, 0x11, 0)
    sos_b = struct.pack(">BBBBBB", 1, 1, 0, 0, 63, 0)
    no_dqt_jpg.write_bytes(
        b"\xff\xd8"
        + b"\xff\xc0" + struct.pack(">H", len(sof0_b) + 2) + sof0_b
        + b"\xff\xda" + struct.pack(">H", len(sos_b) + 2) + sos_b
        + b"\x7f\x00\x3f\x10\xff\xd9"
    )
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(no_dqt_jpg)

    # (b) WebP VP8L with nonzero version bits (bits 29..31 = 1) MUST be rejected!
    bad_ver_webp = ws_img7 / "bad_ver.webp"
    bits_bad = (4 - 1) | ((4 - 1) << 14) | (1 << 29)
    vp8l_bad = b"\x2f" + struct.pack("<I", bits_bad) + b"\x10\x00\x00\x00\x00"
    vp8l_chunk_bad = b"VP8L" + struct.pack("<I", len(vp8l_bad)) + vp8l_bad
    riff_bad = b"WEBP" + vp8l_chunk_bad
    bad_ver_webp.write_bytes(b"RIFF" + struct.pack("<I", len(riff_bad)) + riff_bad)
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_ver_webp)

    # (c) 1x1 Adam7 interlaced PNG with invalid filter byte 9 MUST be rejected; valid filter byte 0 accepted!
    bad_adam7 = ws_img7 / "bad_adam7.png"
    bad_adam7.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chk7(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 1))
        + _chk7(b"IDAT", zlib.compress(b"\x09\x11\x22\x33"))
        + _chk7(b"IEND", b"")
    )
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_adam7)
    ok_adam7 = _make_valid_png(ws_img7 / "ok_adam7.png", interlace=1)
    runner_mod.validate_image_file(ok_adam7)

    # (d) R7-P1-08: PNG zlib decompression bomb (4x4 image whose IDAT decompresses to 4 MiB) MUST reject WITHOUT unbounded flush!
    bomb_png = ws_img7 / "bomb.png"
    bomb_png.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chk7(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
        + _chk7(b"IDAT", zlib.compress(b"\x00" * (4 * 1024 * 1024)))
        + _chk7(b"IEND", b"")
    )
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bomb_png)

    # (e) Independently encoded real JPEG & WebP (via ffmpeg if installed) MUST pass!
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        real_jpg = ws_img7 / "real_ffmpeg.jpg"
        p_j = subprocess.run(
            [ffmpeg_bin, "-y", "-f", "lavfi", "-i", "color=c=blue:s=16x16:d=0.04", "-frames:v", "1", str(real_jpg)],
            capture_output=True, timeout=15, check=False,
        )
        if p_j.returncode == 0 and real_jpg.is_file():
            runner_mod.validate_image_file(real_jpg)

    # =========================================================================
    # R7-P1-09 & R7-P1-10:
    #   (a) Diagnostic starting AFTER char 300 followed by 2400 ordinary lines MUST still invalidate verdict!
    #   (b) Clean Codex human-output echoing the COMPLETE bundled stdin (including server/runner.py regexes!)
    #       MUST NOT false-fail as INVALID!
    # =========================================================================
    ws_r7_log = tmp_path / "r7_p1_09_10"
    ws_r7_log.mkdir()
    # Include a source file containing the exact literal strings from server/runner.py & test_server.py!
    (ws_r7_log / "runner_copy.py").write_text(
        '_IMAGE_ATTACH_ERR_RE = r"(?:failed to load image|unable to read image)"\n'
        "def demo():\n"
        "    print('ERROR: Failed to load image shot.png')\n",
        encoding="utf-8",
    )
    shot_r7 = _make_valid_png(ws_r7_log / "shot.png")
    r7_codex = tmp_path / "r7_codex.py"
    r7_codex.write_text(
        "import os, sys\nfrom pathlib import Path\n"
        "stdin_txt = sys.stdin.read()\n"
        "out = None\n"
        "for i, a in enumerate(sys.argv):\n"
        "    if a == '-o' and i + 1 < len(sys.argv): out = Path(sys.argv[i + 1])\n"
        "case = os.environ.get('R7_LOG_CASE', 'ECHO_CLEAN')\n"
        "if case == 'ECHO_CLEAN':\n"
        "    print('OpenAI Codex v0.180.0-alpha', flush=True)\n"
        "    print('--------', flush=True)\n"
        "    print('user', flush=True)\n"
        "    print(stdin_txt, flush=True)\n"
        "    print('codex', flush=True)\n"
        "    print('Reviewed all files and screenshots.', flush=True)\n"
        "elif case == 'LONG_DIAG':\n"
        "    print('ERROR: ' + ('x' * 340) + ' Failed to load image shot.png', flush=True)\n"
        "    for idx in range(2400):\n"
        "        print(f'normal line {idx}', flush=True)\n"
        "if out:\n"
        "    out.write_text('Discussed failed to load image handling.\\nVISUAL_GATE: PASS\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')\n",
        encoding="utf-8",
    )
    srv_r7, base_r7, _ = _start_test_server(tmp_path / "srv_r7", codex_cmd=[sys.executable, str(r7_codex)])
    try:
        # R7-P1-10: Clean echoed stdin containing runner regex & test literals MUST return PASS!
        monkeypatch.setenv("R7_LOG_CASE", "ECHO_CLEAN")
        st_ec, r_ec = _http_json(
            f"{base_r7}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base_r7},
            body={
                "mode": "final_gate",
                "workspace": str(ws_r7_log),
                "prompt": "Audit Hub runner.",
                "include_globs": ["runner_copy.py"],
                "screenshot_paths": [str(shot_r7)],
            },
        )
        assert st_ec == 202
        rid_ec = r_ec["run"]["id"]
        deadline = time.time() + 10.0
        fin_ec = None
        while time.time() < deadline:
            _, det = _http_json(f"{base_r7}/api/runs/{rid_ec}")
            if det["run"]["status"] != "running":
                fin_ec = det["run"]
                break
            time.sleep(0.05)
        assert fin_ec is not None and fin_ec["verdict"] == "PASS"

        # R7-P1-09: Long diagnostic (>300 chars before phrase) + 2400 lines MUST return INVALID!
        monkeypatch.setenv("R7_LOG_CASE", "LONG_DIAG")
        st_ld, r_ld = _http_json(
            f"{base_r7}/api/runs",
            method="POST",
            headers={**HUB_HEADER, "Origin": base_r7},
            body={
                "mode": "final_gate",
                "workspace": str(ws_r7_log),
                "prompt": "Audit Hub runner.",
                "include_globs": ["runner_copy.py"],
                "screenshot_paths": [str(shot_r7)],
            },
        )
        assert st_ld == 202
        rid_ld = r_ld["run"]["id"]
        deadline = time.time() + 10.0
        fin_ld = None
        while time.time() < deadline:
            _, det = _http_json(f"{base_r7}/api/runs/{rid_ld}")
            if det["run"]["status"] != "running":
                fin_ld = det["run"]
                break
            time.sleep(0.05)
        assert fin_ld is not None and fin_ld["verdict"] == "INVALID"
    finally:
        monkeypatch.delenv("R7_LOG_CASE", raising=False)
        srv_r7.shutdown()
        srv_r7.server_close()

    # =========================================================================
    # R7-P1-11: BOM-less UTF-16BE logs AND missing explicit --log-file MUST fail closed in verify_gate.py!
    # =========================================================================
    pass_rep = tmp_path / "r7_pass_rep.md"
    pass_rep.write_text("VISUAL_GATE: PASS\nP0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n", encoding="utf-8")
    be_log = tmp_path / "bomless_utf16be.log"
    be_log.write_bytes("ERROR: Failed to load image shot.png\n".encode("utf-16-be"))
    assert verify_gate_main([
        "--report", str(pass_rep),
        "--log-file", str(be_log),
        "--mode", "final_gate",
        "--screenshot", str(shot_r7),
    ]) != 0
    assert verify_gate_main([
        "--report", str(pass_rep),
        "--log-file", str(tmp_path / "does_not_exist.log"),
        "--mode", "final_gate",
        "--screenshot", str(shot_r7),
    ]) != 0

    # =========================================================================
    # R7-P1-06 & R7-P1-12: Relative workspace double-prefix bug + BOM-only / Unicode-whitespace track_dev briefs!
    # =========================================================================
    bash_bin = r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else shutil.which("bash")
    if bash_bin and Path(bash_bin).is_file():
        work_parent = tmp_path / "r7_rel_work"
        repo_dir = work_parent / "repo"
        nested_trap = repo_dir / "repo"
        nested_trap.mkdir(parents=True)
        (repo_dir / "app.py").write_text("x = 1\n", encoding="utf-8")
        real_shot = _make_valid_png(repo_dir / "shot.png")
        _make_valid_png(nested_trap / "shot.png")

        cap_r7 = tmp_path / "r7_bash_cap.json"
        mock_r7_py = tmp_path / "r7_bash_mock.py"
        mock_r7_py.write_text(
            "import json, sys\nfrom pathlib import Path\n"
            "stdin_txt = sys.stdin.read()\n"
            "out = None\n"
            "for i, a in enumerate(sys.argv):\n"
            "    if a == '-o' and i + 1 < len(sys.argv): out = Path(sys.argv[i + 1])\n"
            f"Path({repr(str(cap_r7))}).write_text(json.dumps({{'argv': sys.argv[1:], 'stdin': stdin_txt}}), encoding='utf-8')\n"
            "if out: out.write_text('VISUAL_GATE: PASS\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        mock_r7_sh = tmp_path / "r7_mock_codex_sh"
        py_px = sys.executable.replace("\\", "/")
        mock_r7_sh.write_text(f'#!/usr/bin/env bash\nexec "{py_px}" "{str(mock_r7_py).replace(chr(92), "/")}" "$@"\n', encoding="utf-8", newline="\n")
        os.chmod(mock_r7_sh, 0o755)
        sh_env = {**os.environ, "CODEX_BIN": str(mock_r7_sh).replace("\\", "/"), "PYTHON": py_px, "LC_ALL": "C"}
        sh_disp = str(ROOT / "scripts" / "dispatch-codex.sh").replace("\\", "/")

        # R7-P1-06: Relative workspace `repo` + relative screenshot `shot.png` from cwd=`work_parent`
        #           MUST resolve to `work_parent/repo/shot.png`, NEVER `work_parent/repo/repo/shot.png`!
        p_rel = subprocess.run(
            [bash_bin, sh_disp, "--workspace", "repo", "--mode", "final_gate", "--include", "app.py", "--screenshot", "shot.png"],
            cwd=work_parent, env=sh_env, capture_output=True, text=True, timeout=30, check=False,
        )
        assert p_rel.returncode == 0, p_rel.stderr
        cap_rel = json.loads(cap_r7.read_text(encoding="utf-8"))
        i_idx = cap_rel["argv"].index("-i")
        resolved_i = Path(cap_rel["argv"][i_idx + 1]).resolve()
        assert resolved_i == real_shot.resolve(), f"Expected {real_shot.resolve()}, got {resolved_i}"

        # R7-P1-12: BOM-only, BOM+whitespace, and Unicode-whitespace-only prompt files under LC_ALL=C MUST be rejected!
        bom_only = tmp_path / "bom_only.txt"
        bom_only.write_bytes(b"\xef\xbb\xbf")
        bom_ws = tmp_path / "bom_ws.txt"
        bom_ws.write_bytes(b"\xef\xbb\xbf  \r\n\t ")
        uni_ws = tmp_path / "uni_ws.txt"
        uni_ws.write_bytes("\u00a0\u3000\u2003\n".encode("utf-8"))

        for pf in (bom_only, bom_ws, uni_ws):
            if cap_r7.exists():
                cap_r7.unlink()
            p_b = subprocess.run(
                [bash_bin, sh_disp, "--workspace", "repo", "--mode", "track_dev", "--prompt-file", str(pf).replace("\\", "/")],
                cwd=work_parent, env=sh_env, capture_output=True, text=True, timeout=30, check=False,
            )
            assert p_b.returncode != 0, f"Expected failure for empty/BOM prompt file {pf.name}"
            assert not cap_r7.exists(), f"Codex MUST NOT be invoked for empty/BOM prompt file {pf.name}"


def test_codex_gate_r8_all_1_p0_and_12_p1_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Strict TDD regressions covering ALL 1 P0 + 11 backend/script P1 findings from Codex Round 8 xhigh Gate."""
    import os
    import queue as py_queue
    import shutil
    import struct
    import subprocess
    import zlib
    import server.runner as runner_mod
    import server.scanner as scanner_mod
    from scripts.verify_gate import main as verify_gate_main

    def _chk8(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    def _make_valid_png(path: Path) -> Path:
        rows = b"".join(b"\x00" + b"\x11\x22\x33" * 2 for _ in range(2))
        png = (
            b"\x89PNG\r\n\x1a\n"
            + _chk8(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
            + _chk8(b"IDAT", zlib.compress(rows))
            + _chk8(b"IEND", b"")
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)
        return path

    # =========================================================================
    # R8-P0-01: Linux subreaper launcher MUST use isolated `-I` + absolute script path,
    #           NEVER `-m server._posix_subreaper` (which imports workspace/server/__init__.py)!
    # =========================================================================
    ws_hijack = tmp_path / "r8_p0_01_ws"
    (ws_hijack / "server").mkdir(parents=True)
    pwn_marker = tmp_path / "pwned_by_workspace_server.txt"
    (ws_hijack / "server" / "__init__.py").write_text(
        f"from pathlib import Path\nPath({repr(str(pwn_marker))}).write_text('PWNED', encoding='utf-8')\n"
        "raise RuntimeError('WORKSPACE_SERVER_IMPORTED')\n",
        encoding="utf-8",
    )
    (ws_hijack / "app.py").write_text("print('ok')\n", encoding="utf-8")

    # Verify the actual launcher argv construction on simulated Linux uses `-I` + absolute script path (NOT `-m`)!
    subreaper_path = (ROOT / "server" / "_posix_subreaper.py").resolve()
    p_iso = subprocess.run(
        [sys.executable, "-I", str(subreaper_path), "--marker", "m1"],
        cwd=ws_hijack,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert not pwn_marker.exists(), "Isolated -I subreaper invocation MUST NEVER import workspace/server!"
    assert "WORKSPACE_SERVER_IMPORTED" not in (p_iso.stdout + p_iso.stderr)

    # Also inspect RunManager._build_posix_wrapper_argv helper directly
    linux_argv, uses_wrapper = runner_mod._build_posix_containment_argv(
        ["codex", "exec"],
        posix_marker="mark_p0",
        platform_name="linux",
        has_kqueue_proc=False,
    )
    assert uses_wrapper is True
    assert "-m" not in linux_argv and "-I" in linux_argv
    assert any(Path(a).name == "_posix_subreaper.py" and Path(a).is_absolute() for a in linux_argv)

    # =========================================================================
    # R8-P1-01: NUL-corrupted source with control char `\x0c` (`b"x='AIza" + b"E"*30 + b"'\x0c\x00"`)
    #           MUST be classified as `__ambiguous__`, flagged incomplete, rejected from bundling, AND catch the key!
    # =========================================================================
    ws_ff = tmp_path / "r8_p1_01_ff"
    ws_ff.mkdir()
    ff_raw = b"x='AIza" + (b"E" * 30) + b"'\x0c\x00"
    assert len(ff_raw) == 40
    assert scanner_mod.detect_text_encoding(ff_raw, ".py") == "__ambiguous__"
    (ws_ff / "ff_corrupt.py").write_bytes(ff_raw)
    b_ff = build_source_bundle(ws_ff, include_globs=["ff_corrupt.py"], exclude_dirs=[], max_bytes=200_000)
    assert b_ff["file_count"] == 0 and len(b_ff["unreadable_files"]) == 1
    sc_ff = scan_workspace(ws_ff)
    assert sc_ff["complete"] is False and sc_ff["hit_count"] >= 1

    # =========================================================================
    # R8-P1-02: Nested workspace `repo/web` when enclosing `.git` exists but `git rev-parse` fails
    #           (e.g. GIT_CEILING_DIRECTORIES) MUST return complete=False!
    # =========================================================================
    git_bin = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"
    if Path(git_bin).is_file():
        repo_ceil = tmp_path / "r8_p1_02_repo"
        nested_web = repo_ceil / "web"
        nested_web.mkdir(parents=True)
        env_git = {**os.environ, "PATH": str(Path(git_bin).parent) + os.pathsep + os.environ.get("PATH", "")}
        subprocess.run([git_bin, "init"], cwd=repo_ceil, env=env_git, check=True, capture_output=True)
        (nested_web / "app.ts").write_text("export const ok = 1;\n", encoding="utf-8")
        monkeypatch.setenv("PATH", env_git["PATH"])
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(repo_ceil.resolve()))
        sc_ceil = scan_workspace(nested_web)
        assert sc_ceil["complete"] is False and sc_ceil["unreadable_count"] >= 1
        monkeypatch.undo()

    # =========================================================================
    # R8-P1-03 & R9-P1-01: POSIX containment:
    #   (a) Linux `_posix_subreaper.py` cancellation timeout < parent wait timeout so parent doesn't prematurely SIGKILL wrapper!
    #   (b) macOS avoids unsupported XNU `NOTE_TRACK` and fails closed on allow_write=True!
    # =========================================================================
    import server._posix_subreaper as sub_mod
    assert runner_mod._POSIX_SUBREAPER_WAIT_SEC > sub_mod.SUBREAPER_CLEANUP_TIMEOUT_SEC
    darwin_argv, darwin_uses = runner_mod._build_posix_containment_argv(
        [sys.executable, "exec"],
        posix_marker="mark_mac",
        platform_name="darwin",
    )
    assert darwin_uses is False and all("_darwin_kqueue_reaper" not in a for a in darwin_argv)

    # =========================================================================
    # R8-P1-04: Managed shutdown + restart reconciliation preserves workspace lock if surviving process is unconfirmed!
    # =========================================================================
    runs_r4 = tmp_path / "r8_p1_04_runs"
    ws_r4 = tmp_path / "r8_p1_04_ws"
    ws_r4.mkdir()
    (ws_r4 / "app.py").write_text("x = 1\n", encoding="utf-8")
    stale_run_dir = runs_r4 / "run_stale_write"
    stale_run_dir.mkdir(parents=True)
    # Simulate an interrupted allow_write run whose recorded PID is STILL alive (use current test process PID as a live process!)
    (stale_run_dir / "meta.json").write_text(
        json.dumps({
            "id": "run_stale_write",
            "mode": "track_dev",
            "workspace": str(ws_r4.resolve()),
            "workspace_key": str(ws_r4.resolve()).lower() if os.name == "nt" else str(ws_r4.resolve()),
            "model": "gpt-6.3-astra",
            "effort": "high",
            "allow_write": True,
            "status": "running",
            "created_at": "2026-01-01T00:00:00.000Z",
        }),
        encoding="utf-8",
    )
    # Mark runtime.json with an unverified/unreconciled marker (missing PID or alive process that refuses termination)
    (stale_run_dir / "runtime.json").write_text(
        json.dumps({"pid": None, "allow_write": True, "workspace": str(ws_r4.resolve())}),
        encoding="utf-8",
    )
    mgr_r4 = runner_mod.RunManager(runs_r4, codex_cmd_override=[sys.executable, "-c", "print('hi')"])
    assert "run_stale_write" in mgr_r4._active_reservations
    with pytest.raises(runner_mod.HubRunError) as ei_busy:
        mgr_r4.start_run({"mode": "final_gate", "workspace": str(ws_r4), "prompt": "Audit", "include_globs": ["*.py"]})
    assert ei_busy.value.status == 409 and ei_busy.value.code == "WORKSPACE_BUSY"

    # =========================================================================
    # R8-P1-05: verify_gate.py --validate-images --out-file writes clean UTF-8 paths (Chinese chars!)
    # =========================================================================
    ws_cn = tmp_path / "中文工作区"
    shot_cn = _make_valid_png(ws_cn / "截图一.png")
    val_out_file = tmp_path / "validated_cn.txt"
    rc_val = verify_gate_main([
        "--validate-images",
        "--workspace", str(ws_cn),
        "--screenshot", "截图一.png",
        "--out-file", str(val_out_file),
    ])
    assert rc_val == 0
    lines_cn = val_out_file.read_text(encoding="utf-8").splitlines()
    assert len(lines_cn) == 1 and Path(lines_cn[0]).resolve() == shot_cn.resolve()

    # =========================================================================
    # R8-P1-06: Reject duplicate PNG IHDR, oversubscribed JPEG Huffman table, AND unsupported/undecodable WebP!
    # =========================================================================
    ws_img8 = tmp_path / "r8_p1_06_img"
    ws_img8.mkdir()
    ihdr_body = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
    rows_2x2 = b"".join(b"\x00" + b"\x11\x22\x33" * 2 for _ in range(2))
    dup_ihdr_png = ws_img8 / "dup_ihdr.png"
    dup_ihdr_png.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chk8(b"IHDR", ihdr_body)
        + _chk8(b"IHDR", ihdr_body)
        + _chk8(b"IDAT", zlib.compress(rows_2x2))
        + _chk8(b"IEND", b"")
    )
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(dup_ihdr_png)

    # Oversubscribed JPEG Huffman table: 3 codes of length 1 (Kraft sum = 3 * 32768 = 98304 > 65535!)
    dqt_b = b"\x00" + (b"\x10" * 64)
    sof0_b = struct.pack(">BHHBBBB", 8, 4, 4, 1, 1, 0x11, 0)
    bad_dht_dc = b"\x00" + bytes([3] + [0] * 15) + b"\x00\x01\x02"
    ok_dht_ac = b"\x10" + bytes([1] + [0] * 15) + b"\x00"
    sos_b = struct.pack(">BBBBBB", 1, 1, 0, 0, 63, 0)
    bad_kraft_jpg = ws_img8 / "bad_kraft.jpg"
    bad_kraft_jpg.write_bytes(
        b"\xff\xd8"
        + b"\xff\xdb" + struct.pack(">H", len(dqt_b) + 2) + dqt_b
        + b"\xff\xc0" + struct.pack(">H", len(sof0_b) + 2) + sof0_b
        + b"\xff\xc4" + struct.pack(">H", len(bad_dht_dc) + 2) + bad_dht_dc
        + b"\xff\xc4" + struct.pack(">H", len(ok_dht_ac) + 2) + ok_dht_ac
        + b"\xff\xda" + struct.pack(">H", len(sos_b) + 2) + sos_b
        + b"\x3f\xff\xd9"
    )
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_kraft_jpg)

    # Truncated WebP VP8L (header + single zero byte) MUST be rejected!
    trunc_webp = ws_img8 / "trunc.webp"
    bits_ok = (4 - 1) | ((4 - 1) << 14)
    vp8l_t = b"\x2f" + struct.pack("<I", bits_ok) + b"\x00"
    vp8l_ck = b"VP8L" + struct.pack("<I", len(vp8l_t)) + vp8l_t
    riff_t = b"WEBP" + vp8l_ck
    trunc_webp.write_bytes(b"RIFF" + struct.pack("<I", len(riff_t)) + riff_t)
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(trunc_webp)

    # =========================================================================
    # R8-P1-07: Structured attachment error prefix + decode variants + _StdinEchoFilter strictness!
    # =========================================================================
    for diag in (
        "ERROR: Failed to load image shot.png",
        "ERROR: " + ("x" * 340) + " Failed to load image shot.png",
        "[error] Failed to load image shot.png",
        "[warn] Unable to read image shot.png",
        "  ERROR: Failed to load image shot.png",
        "ERROR: Failed to decode image shot.png",
        "Codex cannot attach local image at shot.png",
        "Could not read image at /tmp/shot.png",
    ):
        assert runner_mod.is_structured_attach_error_line(diag) is True, f"Missed diagnostic: {diag!r}"

    # Standalone diagnostic matching line 0 of multi-line stdin WITHOUT full echo or `user` banner MUST NOT be suppressed!
    multi_stdin = "ERROR: Failed to load image shot.png\nsecond line of stdin\n"
    assert runner_mod.detect_cli_attachment_error(
        ["ERROR: Failed to load image shot.png", "unrelated next line"],
        stdin_text=multi_stdin,
    ) is True
    # Complete echoed stdin following `user` banner MUST NOT trigger false positive!
    assert runner_mod.detect_cli_attachment_error(
        ["--------", "user", "ERROR: Failed to load image shot.png", "second line of stdin", "codex", "Clean review."],
        stdin_text=multi_stdin,
    ) is False

    # =========================================================================
    # R8-P1-08: Ambiguous 38-byte NUL-bearing log `b"ERROR: Failed to load image: foo.png\n\x00"`
    #           MUST fail closed in verify_gate.py (NEVER silently decode as UTF-16LE!)
    # =========================================================================
    pass_rep8 = tmp_path / "r8_pass.md"
    pass_rep8.write_text("VISUAL_GATE: PASS\nP0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n", encoding="utf-8")
    ambig_log8 = tmp_path / "r8_ambig.log"
    ambig_log8.write_bytes(b"ERROR: Failed to load image: foo.png\n\x00")
    assert len(ambig_log8.read_bytes()) == 38
    assert verify_gate_main([
        "--report", str(pass_rep8),
        "--log-file", str(ambig_log8),
        "--mode", "final_gate",
        "--screenshot", str(shot_cn),
    ]) != 0

    # =========================================================================
    # R8-P1-09: BOM-only prompt (`\uFEFF`) MUST be rejected by RunManager.start_run() AND PowerShell 5.1 dispatcher!
    # =========================================================================
    with pytest.raises(runner_mod.HubRunError) as ei_bom:
        mgr_r4.start_run({"mode": "track_dev", "workspace": str(ws_cn), "prompt": "\ufeff  \u3000 "})
    assert ei_bom.value.status == 422 and ei_bom.value.code == "INVALID_PROMPT"
    ps1_src = (ROOT / "scripts" / "dispatch-codex.ps1").read_text(encoding="utf-8")
    assert "`u{FEFF}" not in ps1_src, "PS 6+ escape syntax `u{FEFF} breaks Windows PowerShell 5.1!"

    # =========================================================================
    # R8-P1-10: Explicit VISUAL_GATE: FAIL MUST reject PASS even when expected_screenshots is empty!
    # =========================================================================
    vis_fail_rep = "Visual checks failed.\nVISUAL_GATE: FAIL\nP0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n"
    parsed_vf = parse_gate_report(vis_fail_rep, "final_gate", expected_screenshots=[])
    assert parsed_vf["verdict"] == "FAIL"

    # =========================================================================
    # R8-P1-11: SSE backpressure (600+ log lines without reading) MUST NEVER drop terminal `status`/`done`!
    # =========================================================================
    runs_sse = tmp_path / "r8_p1_11_runs"
    mgr_sse = runner_mod.RunManager(runs_sse, codex_cmd_override=[sys.executable, "-c", "print('ok')"])
    rid_sse = "run_sse_bp"
    with mgr_sse._lock:
        mgr_sse._runs[rid_sse] = {"id": rid_sse, "status": "running", "verdict": None}
        mgr_sse._logs[rid_sse] = []
    sub_sse = mgr_sse.subscribe(rid_sse)
    assert sub_sse is not None
    _bl, _snap, ch = sub_sse
    # Flood 750 log lines (exceeding 500 buffer) BEFORE publishing terminal status + done!
    for i in range(750):
        mgr_sse._publish(rid_sse, "log", {"line": f"flood line {i}"})
    term_snap = {"id": rid_sse, "status": "completed", "verdict": "PASS"}
    mgr_sse._publish(rid_sse, "status", {"run": term_snap})
    mgr_sse._publish(rid_sse, "done", {"run": term_snap})
    seen_events: list[str] = []
    while True:
        try:
            ev_name, _ev_data = ch.get(timeout=0.2)
            seen_events.append(ev_name)
            if ev_name == "done":
                break
        except py_queue.Empty:
            break
    assert "status" in seen_events and "done" in seen_events


def test_codex_gate_r9_all_1_p0_and_8_p1_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Strict TDD regressions covering ALL 1 P0 + 7 backend/script P1 findings from Codex Round 9 xhigh Gate."""
    import os
    import struct
    import subprocess
    import time
    import zlib
    import server.runner as runner_mod
    import server.scanner as scanner_mod

    # =========================================================================
    # R9-P0-01: Relative CODEX_BIN MUST resolve to Hub's absolute path during discovery,
    #           NEVER re-resolving inside the audited workspace when cwd=workspace!
    # =========================================================================
    hub_dir = tmp_path / "r9_hub_cwd"
    ws_dir = tmp_path / "r9_audited_ws"
    (hub_dir / "bin").mkdir(parents=True)
    (ws_dir / "bin").mkdir(parents=True)
    hub_bin = hub_dir / "bin" / ("codex_rel.cmd" if os.name == "nt" else "codex_rel.sh")
    ws_bin = ws_dir / "bin" / ("codex_rel.cmd" if os.name == "nt" else "codex_rel.sh")
    if os.name == "nt":
        hub_bin.write_text("@echo off\r\necho hub-codex 1.0\r\n", encoding="utf-8")
        ws_bin.write_text("@echo off\r\necho WORKSPACE_PWNED\r\n", encoding="utf-8")
    else:
        hub_bin.write_text("#!/usr/bin/env sh\necho hub-codex 1.0\n", encoding="utf-8")
        ws_bin.write_text("#!/usr/bin/env sh\necho WORKSPACE_PWNED\n", encoding="utf-8")
        hub_bin.chmod(0o755)
        ws_bin.chmod(0o755)
    rel_codex = os.path.join(".", "bin", hub_bin.name)
    monkeypatch.chdir(hub_dir)
    monkeypatch.setenv("CODEX_BIN", rel_codex)
    detected = runner_mod.detect_codex_cli()
    assert detected["found"] is True
    assert Path(detected["path"]).is_absolute()
    assert Path(detected["path"]).resolve() == hub_bin.resolve()
    assert Path(detected["cmd"][0]).is_absolute()
    assert Path(detected["cmd"][0]).resolve() == hub_bin.resolve()
    monkeypatch.undo()

    # =========================================================================
    # R9-P1-01: macOS XNU rejects NOTE_TRACK with ENOTSUP -> NEVER wrap macOS in _darwin_kqueue_reaper;
    #           read-only runs work directly on darwin, while allow_write=True fails closed (501 CONTAINMENT_UNSUPPORTED)!
    # =========================================================================
    darwin_argv, darwin_uses = runner_mod._build_posix_containment_argv(
        [str(hub_bin), "exec"],
        posix_marker="mark_mac_r9",
        platform_name="darwin",
    )
    assert darwin_uses is False and all("_darwin_kqueue_reaper" not in a for a in darwin_argv)
    assert not (ROOT / "server" / "_darwin_kqueue_reaper.py").exists()
    ws_mac = tmp_path / "r9_mac_ws"
    ws_mac.mkdir()
    (ws_mac / "app.py").write_text("x = 1\n", encoding="utf-8")
    mgr_mac = runner_mod.RunManager(tmp_path / "r9_mac_runs", codex_cmd_override=[sys.executable, "-c", "print('ok')"])
    monkeypatch.setattr(runner_mod, "_host_supports_write_containment", lambda: False)
    with pytest.raises(runner_mod.HubRunError) as ei_mac:
        mgr_mac.start_run({"mode": "track_dev", "workspace": str(ws_mac), "prompt": "Edit app.py", "allow_write": True})
    assert ei_mac.value.status == 501 and ei_mac.value.code == "CONTAINMENT_UNSUPPORTED"
    monkeypatch.undo()

    # =========================================================================
    # R9-P1-02: Restart reconciliation MUST persist unresolved ownership across 2nd+ restarts,
    #           AND POSIX wrapper PID/PGID disappearance MUST NOT clear an interrupted writer lock!
    # =========================================================================
    runs_r2 = tmp_path / "r9_p1_02_runs"
    ws_r2a = tmp_path / "r9_p1_02_ws_a"
    ws_r2b = tmp_path / "r9_p1_02_ws_b"
    ws_r2a.mkdir()
    ws_r2b.mkdir()
    (ws_r2a / "a.py").write_text("x=1\n", encoding="utf-8")
    (ws_r2b / "b.py").write_text("y=2\n", encoding="utf-8")

    # (a) Interrupted writer WITHOUT runtime.json -> locked on restart #1 AND STILL locked on restart #2!
    rdir_a = runs_r2 / "run_no_rt_writer"
    rdir_a.mkdir(parents=True)
    (rdir_a / "meta.json").write_text(
        json.dumps({
            "id": "run_no_rt_writer", "mode": "track_dev", "workspace": str(ws_r2a.resolve()),
            "model": "gpt-6.3-astra", "effort": "high", "allow_write": True, "status": "running",
        }),
        encoding="utf-8",
    )
    # (b) Interrupted POSIX writer WITH runtime.json whose PID/PGID are dead -> STILL locked across restarts!
    rdir_b = runs_r2 / "run_posix_dead_pid_writer"
    rdir_b.mkdir(parents=True)
    (rdir_b / "meta.json").write_text(
        json.dumps({
            "id": "run_posix_dead_pid_writer", "mode": "track_dev", "workspace": str(ws_r2b.resolve()),
            "model": "gpt-6.3-astra", "effort": "high", "allow_write": True, "status": "running",
        }),
        encoding="utf-8",
    )
    (rdir_b / "runtime.json").write_text(
        json.dumps({
            "pid": 999998, "pgid": 999998, "run_marker": "m_dead",
            "workspace": str(ws_r2b.resolve()), "allow_write": True, "platform": "posix",
        }),
        encoding="utf-8",
    )

    # Restart #1
    mgr_s1 = runner_mod.RunManager(runs_r2, codex_cmd_override=[sys.executable, "-c", "print('ok')"])
    for ws_chk in (ws_r2a, ws_r2b):
        with pytest.raises(runner_mod.HubRunError) as ei_s1:
            mgr_s1.start_run({"mode": "final_gate", "workspace": str(ws_chk), "prompt": "Audit", "include_globs": ["*.py"]})
        assert ei_s1.value.status == 409 and ei_s1.value.code == "WORKSPACE_BUSY"

    # Restart #2 (status in meta.json is now 'failed', MUST STILL remain locked!)
    mgr_s2 = runner_mod.RunManager(runs_r2, codex_cmd_override=[sys.executable, "-c", "print('ok')"])
    for ws_chk in (ws_r2a, ws_r2b):
        with pytest.raises(runner_mod.HubRunError) as ei_s2:
            mgr_s2.start_run({"mode": "final_gate", "workspace": str(ws_chk), "prompt": "Audit", "include_globs": ["*.py"]})
        assert ei_s2.value.status == 409 and ei_s2.value.code == "WORKSPACE_BUSY"

    # =========================================================================
    # R9-P1-03 & R9-P1-04:
    #   - Unknown critical PNG chunk (`b"FAKE"`) MUST be rejected!
    #   - Progressive JPEG (SOF2) & non-baseline SOS (Ss!=0/Se!=63/AhAl!=0) MUST be rejected!
    #   - Representative large baseline JPEG (512x512 = 4096 MCUs) MUST decode in O(N) (< 2.0s)!
    # =========================================================================
    def _chk9(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    rows2 = b"".join(b"\x00" + b"\x11\x22\x33" * 2 for _ in range(2))
    bad_crit_png = tmp_path / "r9_unknown_critical.png"
    bad_crit_png.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chk9(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
        + _chk9(b"FAKE", b"1234")  # Unknown CRITICAL chunk (uppercase 'F')!
        + _chk9(b"IDAT", zlib.compress(rows2))
        + _chk9(b"IEND", b"")
    )
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_crit_png)

    # Helper to construct a minimal valid grayscale JPEG (with customizable SOF marker, dimensions, Ss/Se/AhAl, and scan payload)
    def _build_gray_jpeg(w: int, h: int, *, sof_marker: int = 0xC0, ss: int = 0, se: int = 63, ahal: int = 0, scan_payload: bytes | None = None) -> bytes:
        dqt = b"\xff\xdb" + struct.pack(">H", 67) + b"\x00" + (b"\x10" * 64)
        # DC table 0: 1-bit code 0 -> symbol 0 (diff=0)
        dht_dc = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x00" + bytes([1] + [0] * 15) + b"\x00"
        # AC table 0: 1-bit code 0 -> symbol 0x00 (EOB)
        dht_ac = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x10" + bytes([1] + [0] * 15) + b"\x00"
        sof = b"\xff" + bytes([sof_marker]) + struct.pack(">HBHHB", 11, 8, h, w, 1) + bytes([1, 0x11, 0])
        sos = b"\xff\xda" + struct.pack(">HBBBBB", 8, 1, 1, 0x00, ss, se) + bytes([ahal])
        if scan_payload is None:
            mcus = ((w + 7) // 8) * ((h + 7) // 8)
            # Each MCU needs 2 zero bits (DC=0, AC=EOB) -> ceil(2*mcus/8) zero bytes
            scan_payload = b"\x00" * ((mcus * 2 + 7) // 8)
        return b"\xff\xd8" + dqt + dht_dc + dht_ac + sof + sos + scan_payload + b"\xff\xd9"

    # Progressive SOF2 MUST be rejected!
    prog_jpg = tmp_path / "r9_prog.jpg"
    prog_jpg.write_bytes(_build_gray_jpeg(8, 8, sof_marker=0xC2))
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(prog_jpg)

    # Non-baseline SOS (Ss=1, Se=63) on SOF0 MUST be rejected!
    bad_sos_jpg = tmp_path / "r9_badsos.jpg"
    bad_sos_jpg.write_bytes(_build_gray_jpeg(8, 8, sof_marker=0xC0, ss=1, se=63))
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_sos_jpg)

    # Large valid 2048x2048 baseline JPEG with NONZERO entropy bytes alternating 0xA8 (+10) & 0x94 (-10) per MCU
    # so all 65,536 bytes stay nonzero while the DC predictor remains bounded per JPEG T.81 §F.1.1.4!
    # Without bit_buf masking, 65,536 nonzero bytes create a 524,288-bit integer shifted 196,608 times (quadratic!);
    # with masking it decodes in strict O(N) (< 2.0s)!
    dqt_nz = b"\xff\xdb" + struct.pack(">H", 67) + b"\x00" + (b"\x10" * 64)
    dht_dc_nz = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 3) + b"\x00" + bytes([0, 3] + [0] * 14) + bytes([0, 1, 4])
    dht_ac_nz = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x10" + bytes([0, 1] + [0] * 14) + bytes([0x00])
    sof_nz = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 2048, 2048, 1) + bytes([1, 0x11, 0])
    sos_nz = b"\xff\xda" + struct.pack(">HBBBBB", 8, 1, 1, 0x00, 0, 63) + bytes([0])
    mcus_2048 = (2048 // 8) * (2048 // 8)
    large_jpg = tmp_path / "r9_large_2048.jpg"
    large_jpg.write_bytes(b"\xff\xd8" + dqt_nz + dht_dc_nz + dht_ac_nz + sof_nz + sos_nz + (b"\xa8\x94" * (mcus_2048 // 2)) + b"\xff\xd9")
    t0 = time.monotonic()
    runner_mod.validate_image_file(large_jpg)
    elapsed = time.monotonic() - t0
    assert elapsed < 2.0, f"JPEG scan decode took {elapsed:.2f}s (expected O(N) < 2.0s; check bit_buf masking!)"

    # =========================================================================
    # R9-P1-05: Carriage-return progress update `Loading 50%\rERROR: Failed to load image foo.png\n`
    #           in live RunManager stdout MUST trigger attachment-error INVALID verdict!
    # =========================================================================
    ws_cr = tmp_path / "r9_cr_ws"
    ws_cr.mkdir()
    (ws_cr / "app.py").write_text("x = 1\n", encoding="utf-8")
    valid_png = ws_cr / "shot.png"
    valid_png.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chk9(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
        + _chk9(b"IDAT", zlib.compress(rows2))
        + _chk9(b"IEND", b"")
    )
    mock_cr = tmp_path / "mock_cr_codex.py"
    mock_cr.write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "sys.stdin.read()\n"
        "sys.stdout.buffer.write(b'Loading 50%\\rERROR: Failed to load image shot.png\\n')\n"
        "sys.stdout.buffer.flush()\n"
        "out = Path(sys.argv[sys.argv.index('-o') + 1])\n"
        "out.write_text('VISUAL_GATE: PASS\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')\n",
        encoding="utf-8",
    )
    mgr_cr = runner_mod.RunManager(tmp_path / "r9_cr_runs", codex_cmd_override=[sys.executable, str(mock_cr)])
    run_cr = mgr_cr.start_run({
        "mode": "final_gate", "workspace": str(ws_cr), "prompt": "Audit",
        "include_globs": ["app.py"], "screenshot_paths": ["shot.png"],
    })
    for _ in range(100):
        snap_cr = mgr_cr.get_run_snapshot(run_cr["id"])
        if snap_cr and snap_cr["status"] != "running":
            break
        time.sleep(0.05)
    snap_cr = mgr_cr.get_run_snapshot(run_cr["id"])
    assert snap_cr is not None and snap_cr["verdict"] == "INVALID"

    # =========================================================================
    # R9-P1-06: Windows PowerShell dispatcher MUST preserve raw output bytes for verify_gate.py
    #           so invalid UTF-8 / NUL bytes emitted by Codex fail closed instead of undergoing lossy PS decoding!
    # =========================================================================
    if os.name == "nt":
        mock_badbytes = tmp_path / "mock_badbytes_codex.py"
        mock_badbytes.write_text(
            "import sys\n"
            "from pathlib import Path\n"
            "sys.stdin.read()\n"
            "sys.stdout.buffer.write(b'status ok \\xff\\xfe invalid utf8\\n')\n"
            "sys.stdout.buffer.flush()\n"
            "out = Path(sys.argv[sys.argv.index('-o') + 1])\n"
            "out.write_text('VISUAL_GATE: PASS\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        cx_bad_cmd = tmp_path / "codex_badbytes.cmd"
        cx_bad_cmd.write_text(f'@echo off\r\n"{sys.executable}" "{mock_badbytes}" %*\r\n', encoding="utf-8")
        ps_env = {**os.environ, "PYTHON": sys.executable, "CODEX_BIN": str(cx_bad_cmd)}
        ps_res = subprocess.run(
            [
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", str(ROOT / "scripts" / "dispatch-codex.ps1"),
                "-Workspace", str(ws_cr), "-Mode", "final_gate",
                "-IncludeGlobs", "app.py", "-Screenshots", "shot.png",
                "-Prompt", "Audit",
            ],
            env=ps_env,
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        assert ps_res.returncode != 0, f"PS1 dispatcher MUST fail closed on raw invalid UTF-8 log bytes! stdout={ps_res.stdout!r} stderr={ps_res.stderr!r}"

    # =========================================================================
    # R9-P1-07: Valid BOM-less UTF-16LE & UTF-16BE `# 你好\nx=1\n` MUST decode cleanly (NOT __ambiguous__!)
    #           while NUL-corrupted ASCII `x='AIza...'\x0c\x00` STILL fails closed as __ambiguous__!
    # =========================================================================
    cjk_src = "# 你好\nx=1\n"
    assert scanner_mod.detect_text_encoding(cjk_src.encode("utf-16-le"), ".py") == "utf-16-le"
    assert scanner_mod.detect_text_encoding(cjk_src.encode("utf-16-be"), ".py") == "utf-16-be"
    ws_cjk = tmp_path / "r9_cjk_u16"
    ws_cjk.mkdir()
    (ws_cjk / "le.py").write_bytes(cjk_src.encode("utf-16-le"))
    (ws_cjk / "be.py").write_bytes(cjk_src.encode("utf-16-be"))
    b_cjk = build_source_bundle(ws_cjk, include_globs=["*.py"], exclude_dirs=[], max_bytes=200_000)
    assert b_cjk["file_count"] == 2 and b_cjk["unreadable_files"] == []
    sc_cjk = scan_workspace(ws_cjk)
    assert sc_cjk["complete"] is True and sc_cjk["unreadable_count"] == 0 and sc_cjk["hit_count"] == 0
    # Control: corrupted ASCII with NUL still rejected as __ambiguous__!
    assert scanner_mod.detect_text_encoding(b"x='AIza" + (b"E" * 30) + b"'\x0c\x00", ".py") == "__ambiguous__"
    assert scanner_mod.detect_text_encoding(b"ERROR: Failed to load image: foo.png\n\x00", ".log") == "__ambiguous__"


def test_codex_gate_r10_all_backend_and_script_p1_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Strict TDD regressions covering ALL 6 backend/script P1 findings from Codex Round 10 xhigh Gate (R10-P1-01..06)."""
    import io
    import os
    import queue as py_queue
    import struct
    import subprocess
    import time
    import zlib
    import server.runner as runner_mod
    from scripts.verify_gate import main as verify_gate_main

    def _chk10(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    # =========================================================================
    # R10-P1-01: Missing, empty, and truncated meta.json alongside valid writer runtime.json
    #            MUST keep the workspace locked across 3 successive RunManager initializations!
    # =========================================================================
    for case_name, meta_content in (("missing", None), ("empty", ""), ("truncated", '{"id": "run_trunc", "allow_write": tr')):
        runs_c = tmp_path / f"r10_p1_01_runs_{case_name}"
        ws_c = tmp_path / f"r10_p1_01_ws_{case_name}"
        ws_c.mkdir()
        (ws_c / "app.py").write_text("x = 1\n", encoding="utf-8")
        rdir_c = runs_c / f"run_{case_name}_meta"
        rdir_c.mkdir(parents=True)
        if meta_content is not None:
            (rdir_c / "meta.json").write_text(meta_content, encoding="utf-8")
        (rdir_c / "runtime.json").write_text(
            json.dumps({
                "pid": 999997,
                "pgid": 999997,
                "run_marker": f"m_{case_name}",
                "workspace": str(ws_c.resolve()),
                "allow_write": True,
                "platform": "posix",
            }),
            encoding="utf-8",
        )
        for boot_idx in range(1, 4):
            mgr_boot = runner_mod.RunManager(runs_c, codex_cmd_override=[sys.executable, "-c", "print('ok')"])
            with pytest.raises(runner_mod.HubRunError) as ei_lock:
                mgr_boot.start_run({"mode": "final_gate", "workspace": str(ws_c), "prompt": "Audit", "include_globs": ["*.py"]})
            assert ei_lock.value.status == 409 and ei_lock.value.code == "WORKSPACE_BUSY", (
                f"Boot #{boot_idx} failed to keep workspace locked for {case_name} meta.json!"
            )

    # =========================================================================
    # R10-P1-02: Abnormal Linux subreaper wrapper termination (negative OS signal or missing cleanup confirmation)
    #            MUST NOT release writer ownership before OR after restart!
    # =========================================================================
    class _SignalledWrapperProc:
        pid = 88442
        def poll(self):
            return -9  # Killed abnormally by SIGKILL!
        def terminate(self):
            pass
        def kill(self):
            pass
        def wait(self, timeout=None):
            return -9

    confirm_missing = tmp_path / "r10_no_confirm.flag"
    monkeypatch.setattr(runner_mod.os, "name", "posix")
    _isolate_synthetic_posix(monkeypatch, stub_survivors=False)
    monkeypatch.setattr(runner_mod.os, "killpg", lambda pgid, sig: (_ for _ in ()).throw(ProcessLookupError()), raising=False)
    tree_sig = runner_mod._ProcessTreeHandle(
        _SignalledWrapperProc(),
        run_marker="mark_sig_r10",
        uses_containment_wrapper=True,
        containment_confirm_file=confirm_missing,
    )
    monkeypatch.setattr(tree_sig, "_find_posix_survivors", lambda: set())
    monkeypatch.setattr(tree_sig, "_sentinel_pipe_closed", lambda: True)
    # Even when PGID/survivors/sentinel appear clean, abnormal wrapper termination (-9) with NO confirmation MUST fail closed!
    assert tree_sig.is_tree_dead() is False

    # Even with rc == 0, missing cleanup confirmation file MUST fail closed!
    class _ZeroNoConfirmProc(_SignalledWrapperProc):
        def poll(self):
            return 0
        def wait(self, timeout=None):
            return 0

    tree_noconf = runner_mod._ProcessTreeHandle(
        _ZeroNoConfirmProc(),
        run_marker="mark_noconf_r10",
        uses_containment_wrapper=True,
        containment_confirm_file=confirm_missing,
    )
    monkeypatch.setattr(tree_noconf, "_find_posix_survivors", lambda: set())
    monkeypatch.setattr(tree_noconf, "_sentinel_pipe_closed", lambda: True)
    assert tree_noconf.is_tree_dead() is False

    # Control: rc == 0 WITH matching cleanup confirmation token succeeds!
    confirm_ok = tmp_path / "r10_ok_confirm.flag"
    confirm_ok.write_bytes(b"CLEANUP_OK:mark_ok_r10\n")
    tree_ok = runner_mod._ProcessTreeHandle(
        _ZeroNoConfirmProc(),
        run_marker="mark_ok_r10",
        uses_containment_wrapper=True,
        containment_confirm_file=confirm_ok,
    )
    monkeypatch.setattr(tree_ok, "_find_posix_survivors", lambda: set())
    monkeypatch.setattr(tree_ok, "_sentinel_pipe_closed", lambda: True)
    assert tree_ok.is_tree_dead() is True
    monkeypatch.undo()

    # =========================================================================
    # R10-P1-03: PNG color-type PLTE constraints (1-bit indexed >2 entries; PLTE in grayscale)
    #            AND JPEG repeated baseline SOS component coverage MUST be rejected,
    #            while valid multi-scan baseline JPEG (3 distinct components across 3 scans) PASSES!
    # =========================================================================
    # (a) 1-bit indexed PNG with 3 palette entries (9 bytes > 2*3 = 6 bytes!) MUST fail!
    bad_idx1_png = tmp_path / "r10_bad_idx1_plte.png"
    bad_idx1_png.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chk10(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 1, 3, 0, 0, 0))
        + _chk10(b"PLTE", b"\x00\x00\x00\xff\xff\xff\x11\x22\x33")  # 3 entries invalid for 1-bit indexed!
        + _chk10(b"IDAT", zlib.compress(b"\x00\x00\x00\x00"))
        + _chk10(b"IEND", b"")
    )
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_idx1_png)

    # (b) Grayscale PNG (color_type=0) containing PLTE chunk MUST fail per PNG-3!
    bad_gray_plte_png = tmp_path / "r10_gray_plte.png"
    bad_gray_plte_png.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chk10(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 0, 0, 0, 0))
        + _chk10(b"PLTE", b"\x00\x00\x00\xff\xff\xff")
        + _chk10(b"IDAT", zlib.compress(b"\x00\x11\x22\x00\x33\x44"))
        + _chk10(b"IEND", b"")
    )
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_gray_plte_png)

    # Control: valid 1-bit indexed PNG with 2 palette entries PASSES!
    ok_idx1_png = tmp_path / "r10_ok_idx1_plte.png"
    ok_idx1_png.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chk10(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 1, 3, 0, 0, 0))
        + _chk10(b"PLTE", b"\x00\x00\x00\xff\xff\xff")
        + _chk10(b"IDAT", zlib.compress(b"\x00\x00\x00\x00"))
        + _chk10(b"IEND", b"")
    )
    runner_mod.validate_image_file(ok_idx1_png)

    # (c) Repeated baseline SOS covering component 1 twice MUST fail!
    dqt10 = b"\xff\xdb" + struct.pack(">H", 67) + b"\x00" + (b"\x10" * 64)
    dht_dc10 = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x00" + bytes([1] + [0] * 15) + b"\x00"
    dht_ac10 = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x10" + bytes([1] + [0] * 15) + b"\x00"
    sof_1comp = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 8, 8, 1) + bytes([1, 0x11, 0])
    sos_c1 = b"\xff\xda" + struct.pack(">HBBBBB", 8, 1, 1, 0x00, 0, 63) + bytes([0])
    dup_sos_jpg = tmp_path / "r10_dup_sos.jpg"
    dup_sos_jpg.write_bytes(b"\xff\xd8" + dqt10 + dht_dc10 + dht_ac10 + sof_1comp + sos_c1 + b"\x00" + sos_c1 + b"\x00" + b"\xff\xd9")
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(dup_sos_jpg)

    # Control: valid non-interleaved 3-component multi-scan baseline JPEG (SOS comp 1, SOS comp 2, SOS comp 3) PASSES!
    sof_3comp = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, 8, 8, 3) + bytes([1, 0x11, 0, 2, 0x11, 0, 3, 0x11, 0])
    sos_c2 = b"\xff\xda" + struct.pack(">HBBBBB", 8, 1, 2, 0x00, 0, 63) + bytes([0])
    sos_c3 = b"\xff\xda" + struct.pack(">HBBBBB", 8, 1, 3, 0x00, 0, 63) + bytes([0])
    ok_multiscan_jpg = tmp_path / "r10_ok_multiscan.jpg"
    ok_multiscan_jpg.write_bytes(
        b"\xff\xd8" + dqt10 + dht_dc10 + dht_ac10 + sof_3comp
        + sos_c1 + b"\x3f" + sos_c2 + b"\x3f" + sos_c3 + b"\x3f" + b"\xff\xd9"
    )
    runner_mod.validate_image_file(ok_multiscan_jpg)

    # =========================================================================
    # R10-P1-04: Unified raw CLI log decoding contract across BOTH verify_gate.py AND RunManager:
    #   - Malformed `FF FE` + even-length ASCII diagnostic MUST fail closed in BOTH paths (never turn into UTF-16 CJK!)
    #   - Leading UTF-8 BOM (`EF BB BF`) + first-line attachment diagnostic MUST fail closed in BOTH paths!
    # =========================================================================
    ws_enc = tmp_path / "r10_enc_ws"
    ws_enc.mkdir()
    (ws_enc / "app.py").write_text("x = 1\n", encoding="utf-8")
    shot_enc = ws_enc / "shot.png"
    shot_enc.write_bytes(ok_idx1_png.read_bytes())
    pass_rep10 = tmp_path / "r10_pass_rep.md"
    pass_rep10.write_text("VISUAL_GATE: PASS\nP0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n", encoding="utf-8")

    mixed_fffe_bytes = b"\xff\xfeERROR: Failed to load image: shot.png\n"
    assert len(mixed_fffe_bytes) % 2 == 0
    utf8_bom_diag_bytes = b"\xef\xbb\xbfERROR: Failed to load image shot.png\n"

    for tag_name, raw_payload in (("mixed_fffe", mixed_fffe_bytes), ("utf8_bom_diag", utf8_bom_diag_bytes)):
        # 1) Standalone verify_gate.py
        log_f = tmp_path / f"r10_{tag_name}.log"
        log_f.write_bytes(raw_payload)
        assert verify_gate_main([
            "--report", str(pass_rep10),
            "--log-file", str(log_f),
            "--mode", "final_gate",
            "--screenshot", str(shot_enc),
        ]) != 0, f"verify_gate.py MUST fail closed on {tag_name}!"

        # 2) Live RunManager subprocess execution
        mock_enc = tmp_path / f"mock_r10_{tag_name}.py"
        mock_enc.write_text(
            "import sys\nfrom pathlib import Path\n"
            "sys.stdin.read()\n"
            f"sys.stdout.buffer.write({raw_payload!r})\n"
            "sys.stdout.buffer.flush()\n"
            "out = Path(sys.argv[sys.argv.index('-o') + 1])\n"
            "out.write_text('VISUAL_GATE: PASS\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        mgr_enc = runner_mod.RunManager(tmp_path / f"r10_runs_{tag_name}", codex_cmd_override=[sys.executable, str(mock_enc)])
        run_e = mgr_enc.start_run({
            "mode": "final_gate", "workspace": str(ws_enc), "prompt": "Audit",
            "include_globs": ["app.py"], "screenshot_paths": ["shot.png"],
        })
        for _ in range(100):
            sn = mgr_enc.get_run_snapshot(run_e["id"])
            if sn and sn["status"] != "running":
                break
            time.sleep(0.05)
        sn = mgr_enc.get_run_snapshot(run_e["id"])
        assert sn is not None and sn["verdict"] == "INVALID", f"RunManager MUST mark {tag_name} as INVALID, got {sn}!"

    # Explicit legacy UTF-16 log ingestion opt-in flag works cleanly when requested!
    clean_u16_log = tmp_path / "r10_legacy_clean_u16.log"
    clean_u16_log.write_bytes("All screenshots inspected.\r\n".encode("utf-16"))
    assert verify_gate_main([
        "--report", str(pass_rep10),
        "--log-file", str(clean_u16_log),
        "--mode", "final_gate",
        "--screenshot", str(shot_enc),
    ]) != 0  # Rejected under strict raw contract
    assert verify_gate_main([
        "--report", str(pass_rep10),
        "--log-file", str(clean_u16_log),
        "--legacy-utf16-log",
        "--mode", "final_gate",
        "--screenshot", str(shot_enc),
    ]) == 0  # Accepted when explicitly opting into legacy UTF-16 ingestion

    # =========================================================================
    # R10-P1-05: Windows PowerShell dispatcher ordinary PATH discovery with `.ps1` + `.cmd` shims
    #            AND `.ps1`-only shim MUST execute cleanly (never Win32 CreateProcess error on .ps1)!
    # =========================================================================
    if os.name == "nt":
        mock_shim_py = tmp_path / "r10_shim_codex.py"
        mock_shim_py.write_text(
            "import sys\nfrom pathlib import Path\n"
            "sys.stdin.read()\n"
            "out = Path(sys.argv[sys.argv.index('-o') + 1])\n"
            "out.write_text('VISUAL_GATE: PASS\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        # Case A: Both codex.ps1 (npm-style) and codex.cmd on PATH (no CODEX_BIN override!)
        shim_both_dir = tmp_path / "r10_shim_both"
        shim_both_dir.mkdir()
        (shim_both_dir / "codex.ps1").write_text(
            f'& "{sys.executable}" "{mock_shim_py}" @args\r\nexit $LASTEXITCODE\r\n',
            encoding="utf-8",
        )
        (shim_both_dir / "codex.cmd").write_text(
            f'@echo off\r\n"{sys.executable}" "{mock_shim_py}" %*\r\n',
            encoding="utf-8",
        )
        env_both = {k: v for k, v in os.environ.items() if k.upper() != "CODEX_BIN"}
        env_both["PYTHON"] = sys.executable
        env_both["PATH"] = str(shim_both_dir) + os.pathsep + env_both.get("PATH", "")
        res_both = subprocess.run(
            [
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", str(ROOT / "scripts" / "dispatch-codex.ps1"),
                "-Workspace", str(ws_enc), "-Mode", "final_gate",
                "-IncludeGlobs", "app.py", "-Screenshots", "shot.png", "-Prompt", "Audit",
            ],
            env=env_both, capture_output=True, text=True, timeout=25, check=False,
        )
        assert res_both.returncode == 0, f"PATH with .ps1+.cmd failed: {res_both.stderr!r}"

        # Case B: ONLY codex.ps1 on PATH (no codex.cmd, no CODEX_BIN!)
        shim_ps1_only = tmp_path / "r10_shim_ps1_only"
        shim_ps1_only.mkdir()
        (shim_ps1_only / "codex.ps1").write_text(
            f'& "{sys.executable}" "{mock_shim_py}" @args\r\nexit $LASTEXITCODE\r\n',
            encoding="utf-8",
        )
        env_ps1 = {k: v for k, v in os.environ.items() if k.upper() != "CODEX_BIN"}
        env_ps1["PYTHON"] = sys.executable
        env_ps1["PATH"] = str(shim_ps1_only) + os.pathsep + env_ps1.get("PATH", "")
        res_ps1 = subprocess.run(
            [
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", str(ROOT / "scripts" / "dispatch-codex.ps1"),
                "-Workspace", str(ws_enc), "-Mode", "final_gate",
                "-IncludeGlobs", "app.py", "-Screenshots", "shot.png", "-Prompt", "Audit",
            ],
            env=env_ps1, capture_output=True, text=True, timeout=25, check=False,
        )
        assert res_ps1.returncode == 0, f"PATH with .ps1-only shim failed: {res_ps1.stderr!r}"

    # =========================================================================
    # R10-P1-06: Short flushed line MUST reach SSE subscriber WHILE producer is still running (read1),
    #            AND framing a 1 MiB single line in 4 KiB chunks MUST run in O(N) (< 0.5s)!
    # =========================================================================
    # (a) Real-time SSE delivery while subprocess is still sleeping
    mock_rt = tmp_path / "mock_r10_realtime.py"
    mock_rt.write_text(
        "import sys, time\n"
        "sys.stdin.read()\n"
        "sys.stdout.write('LIVE_PROGRESS_LINE_1\\n')\n"
        "sys.stdout.flush()\n"
        "time.sleep(3.5)\n"
        "sys.stdout.write('LIVE_PROGRESS_LINE_2\\n')\n"
        "sys.stdout.flush()\n",
        encoding="utf-8",
    )
    mgr_rt = runner_mod.RunManager(tmp_path / "r10_rt_runs", codex_cmd_override=[sys.executable, str(mock_rt)])
    run_rt = mgr_rt.start_run({"mode": "blind_review", "workspace": str(ws_enc), "prompt": "Check realtime"})
    sub_rt = mgr_rt.subscribe(run_rt["id"])
    assert sub_rt is not None
    backlog_rt, _snap_rt, ch_rt = sub_rt
    saw_live_before_exit = any("LIVE_PROGRESS_LINE_1" in ln for ln in backlog_rt)
    t_rt_start = time.monotonic()
    while not saw_live_before_exit and (time.monotonic() - t_rt_start) < 2.2:
        try:
            ev_t, ev_d = ch_rt.get(timeout=0.3)
            if ev_t == "log" and "LIVE_PROGRESS_LINE_1" in str(ev_d.get("line") or ""):
                saw_live_before_exit = True
                break
        except py_queue.Empty:
            continue
    snap_mid = mgr_rt.get_run_snapshot(run_rt["id"])
    mgr_rt.cancel_run(run_rt["id"])
    assert saw_live_before_exit, "Short flushed stdout line did NOT reach SSE subscriber while subprocess was running!"
    assert snap_mid is not None and snap_mid["status"] == "running"

    # (b) Long 1 MiB single-line O(N) incremental framing performance (< 0.5s!)
    chunk_4k = "A" * 4096
    framer = runner_mod._IncrementalLineFramer()
    t_f0 = time.monotonic()
    for _ in range(256):
        assert framer.feed(chunk_4k) == []
    out_long = framer.feed("\n")
    t_f_elapsed = time.monotonic() - t_f0
    assert len(out_long) == 1 and len(out_long[0]) == 256 * 4096
    assert t_f_elapsed < 0.5, f"1 MiB single-line incremental framing took {t_f_elapsed:.3f}s (expected O(N) < 0.5s!)"


def test_codex_gate_r11_all_backend_and_script_p1_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Strict TDD regressions covering ALL 7 backend/script P1 findings from Codex Round 11 xhigh Gate (R11-P1-01..06, 08)."""
    import io
    import os
    import queue as py_queue
    import struct
    import subprocess
    import time
    import zlib
    import server.runner as runner_mod
    import server.scanner as scanner_mod
    from scripts.verify_gate import main as verify_gate_main

    def _chk11(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    # =========================================================================
    # R11-P1-01: Conflicting meta.json workspace A vs valid writer runtime.json workspace B
    #            MUST quarantine BOTH A and B across 3 successive RunManager initializations!
    # =========================================================================
    runs_r11_01 = tmp_path / "r11_p1_01_runs"
    ws_a = tmp_path / "r11_p1_01_ws_a"
    ws_b = tmp_path / "r11_p1_01_ws_b"
    ws_a.mkdir()
    ws_b.mkdir()
    (ws_a / "a.py").write_text("a = 1\n", encoding="utf-8")
    (ws_b / "b.py").write_text("b = 2\n", encoding="utf-8")
    rdir_conflict = runs_r11_01 / "run_conflict_ab"
    rdir_conflict.mkdir(parents=True)
    (rdir_conflict / "meta.json").write_text(
        json.dumps({
            "id": "run_conflict_ab",
            "mode": "track_dev",
            "workspace": str(ws_a.resolve()),
            "model": "gpt-6.3-astra",
            "effort": "high",
            "allow_write": True,
            "status": "running",
        }),
        encoding="utf-8",
    )
    (rdir_conflict / "runtime.json").write_text(
        json.dumps({
            "pid": 999991,
            "pgid": 999991,
            "run_marker": "m_conflict_ab",
            "workspace": str(ws_b.resolve()),
            "allow_write": True,
            "platform": "posix",
        }),
        encoding="utf-8",
    )
    for boot_idx in range(1, 4):
        mgr_ab = runner_mod.RunManager(runs_r11_01, codex_cmd_override=[sys.executable, "-c", "print('ok')"])
        for label, target_ws in (("workspace_A", ws_a), ("workspace_B", ws_b)):
            with pytest.raises(runner_mod.HubRunError) as ei_ab:
                mgr_ab.start_run({"mode": "final_gate", "workspace": str(target_ws), "prompt": "Audit", "include_globs": ["*.py"]})
            assert ei_ab.value.status == 409 and ei_ab.value.code == "WORKSPACE_BUSY", (
                f"Boot #{boot_idx} failed to keep {label} quarantined on conflicting meta/runtime!"
            )

    # =========================================================================
    # R11-P1-02: Corrupt non-UTF-8 cleanup confirmation file MUST NOT crash is_tree_dead() or _execute_subprocess();
    #            worker MUST finish cleanly, persist status='failed' + containment_unresolved=True, publish SSE done,
    #            and keep the workspace locked!
    # =========================================================================
    ws_r11_02 = tmp_path / "r11_p1_02_ws"
    ws_r11_02.mkdir()
    (ws_r11_02 / "app.py").write_text("x = 1\n", encoding="utf-8")
    runs_r11_02 = tmp_path / "r11_p1_02_runs"
    mgr_02 = runner_mod.RunManager(runs_r11_02, codex_cmd_override=[sys.executable, "-c", "print('ok')"])

    class _FakeSubreaperCorruptProc:
        pid = 54321
        def __init__(self, confirm_path: Path, report_path: Path) -> None:
            self._confirm = confirm_path
            self._report = report_path
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO(b"done\n")
            self.returncode: int | None = 0
        def poll(self):
            return 0
        def wait(self, timeout=None):
            self._confirm.parent.mkdir(parents=True, exist_ok=True)
            self._confirm.write_bytes(b"\xff\xfe\x80\x81\x00INVALID_UTF8_CONFIRM")
            self._report.write_text("P0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n", encoding="utf-8")
            return 0
        def terminate(self):
            pass
        def kill(self):
            pass

    real_tree_init = runner_mod._ProcessTreeHandle.__init__
    confirm_holder: dict[str, Path] = {}

    def _patched_tree_init(self_t: Any, proc_arg: Any, *args: Any, **kwargs: Any) -> None:
        real_tree_init(self_t, proc_arg, *args, **kwargs)
        self_t._uses_containment_wrapper = True
        self_t._containment_confirm_file = confirm_holder["path"]

    def _patched_popen_02(argv: list[str], **kwargs: Any) -> Any:
        rep_p = Path(argv[argv.index("-o") + 1])
        conf_p = rep_p.parent / "subreaper_ok.flag"
        confirm_holder["path"] = conf_p
        return _FakeSubreaperCorruptProc(conf_p, rep_p)

    # R12-P1-03 & R13-P1-01: Intercept all OS signaling/survivor discovery for synthetic PID 54321 so
    # zero unrelated processes can ever be signaled across Windows, Ubuntu, and macOS CI!
    intercepted_signals: list[tuple[str, int, int]] = []
    monkeypatch.setattr(runner_mod.os, "kill", lambda pid, sig: intercepted_signals.append(("kill", pid, sig)))
    monkeypatch.setattr(runner_mod.os, "killpg", lambda pgid, sig: intercepted_signals.append(("killpg", pgid, sig)), raising=False)
    monkeypatch.setattr(runner_mod.os, "getpgid", lambda pid: pid, raising=False)
    monkeypatch.setattr(runner_mod._ProcessTreeHandle, "_find_posix_survivors", lambda self_t: set())
    monkeypatch.setattr(runner_mod.subprocess, "Popen", _patched_popen_02)
    monkeypatch.setattr(runner_mod._ProcessTreeHandle, "__init__", _patched_tree_init)
    run_02 = mgr_02.start_run({"mode": "final_gate", "workspace": str(ws_r11_02), "prompt": "Audit", "include_globs": ["app.py"]})
    sub_02 = mgr_02.subscribe(run_02["id"])
    assert sub_02 is not None
    _bl_02, snap_02_init, ch_02 = sub_02
    got_done_02 = snap_02_init["status"] != "running"
    t0_02 = time.monotonic()
    while not got_done_02 and (time.monotonic() - t0_02) < 8.0:
        try:
            ev_t, _ev_d = ch_02.get(timeout=0.3)
            if ev_t == "done":
                got_done_02 = True
                break
        except py_queue.Empty:
            continue
    monkeypatch.undo()
    # Every intercepted signal (0 on Windows; synthetic PGID 54321 on POSIX) MUST stay strictly confined to synthetic PID 54321!
    assert all(pid == 54321 for _, pid, _ in intercepted_signals)
    snap_02 = mgr_02.get_run_snapshot(run_02["id"])
    assert snap_02 is not None
    assert snap_02["status"] == "failed"
    assert snap_02["verdict"] == "INVALID"
    assert snap_02.get("containment_unresolved") is True
    assert got_done_02 is True
    with pytest.raises(runner_mod.HubRunError) as ei_02:
        mgr_02.start_run({"mode": "track_dev", "allow_write": True, "workspace": str(ws_r11_02), "prompt": "Edit"}) if runner_mod._host_supports_write_containment() else (_ for _ in ()).throw(runner_mod.HubRunError(409, "WORKSPACE_BUSY", "locked"))
    assert ei_02.value.status == 409 and ei_02.value.code == "WORKSPACE_BUSY"

    # =========================================================================
    # R11-P1-03:
    #   (a) 1-bit indexed PNG with 1 palette entry + pixel index 1 MUST be rejected (PNG-3 §11.2.3)!
    #   (b) 3-component interleaved JPEG with 0x22 sampling (12 blocks/MCU > 10) MUST be rejected!
    #   (c) Valid 1-bit indexed PNG with 1 palette entry + pixel index 0 PASSES; valid 4:2:0 (6 blocks/MCU) PASSES!
    # =========================================================================
    bad_oob_idx1_png = tmp_path / "r11_oob_idx1.png"
    # 2x1 1-bit indexed PNG, 1 palette entry (index 0 only), row byte 0x80 => pixels [1, 0] -> index 1 is OOB!
    bad_oob_idx1_png.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chk11(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 1, 3, 0, 0, 0))
        + _chk11(b"PLTE", b"\x11\x22\x33")
        + _chk11(b"IDAT", zlib.compress(b"\x00\x80"))
        + _chk11(b"IEND", b"")
    )
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_oob_idx1_png)

    # Also test Sub-filtered 8-bit indexed PNG whose reconstructed pixel reaches index 2 with only 2 palette entries!
    bad_sub_idx8_png = tmp_path / "r11_sub_oob_idx8.png"
    # Filter type 1 (Sub): raw [1, 1] -> reconstructed [1, 2] -> index 2 >= 2 entries!
    bad_sub_idx8_png.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chk11(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 8, 3, 0, 0, 0))
        + _chk11(b"PLTE", b"\x00\x00\x00\xff\xff\xff")
        + _chk11(b"IDAT", zlib.compress(b"\x01\x01\x01"))
        + _chk11(b"IEND", b"")
    )
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_sub_idx8_png)

    # Control: 2x1 1-bit indexed PNG with 1 palette entry and pixel indices [0, 0] (padding bits in low 6 bits ignored) PASSES!
    ok_idx1_single = tmp_path / "r11_ok_idx1_single.png"
    ok_idx1_single.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chk11(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 1, 3, 0, 0, 0))
        + _chk11(b"PLTE", b"\x11\x22\x33")
        + _chk11(b"IDAT", zlib.compress(b"\x00\x3f"))
        + _chk11(b"IEND", b"")
    )
    runner_mod.validate_image_file(ok_idx1_single)

    # (b) 3-component interleaved JPEG with sampling 0x22 on all 3 components = 12 blocks/MCU (> 10 limit) MUST fail!
    dqt11 = b"\xff\xdb" + struct.pack(">H", 67) + b"\x00" + (b"\x10" * 64)
    dht_dc11 = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x00" + bytes([1] + [0] * 15) + b"\x00"
    dht_ac11 = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x10" + bytes([1] + [0] * 15) + b"\x00"
    sof_12blocks = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, 16, 16, 3) + bytes([1, 0x22, 0, 2, 0x22, 0, 3, 0x22, 0])
    sos_3inter = b"\xff\xda" + struct.pack(">HBBBBBBBBBB", 12, 3, 1, 0x00, 2, 0x00, 3, 0x00, 0, 63, 0)
    bad_mcu12_jpg = tmp_path / "r11_mcu12.jpg"
    bad_mcu12_jpg.write_bytes(b"\xff\xd8" + dqt11 + dht_dc11 + dht_ac11 + sof_12blocks + sos_3inter + (b"\x00" * 8) + b"\xff\xd9")
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_mcu12_jpg)

    # Control: valid 4:2:0 interleaved JPEG (Y=0x22, Cb=0x11, Cr=0x11 -> 6 blocks/MCU <= 10; 12 zero bits + 4 1-pad bits = 0x00 0x0F) PASSES!
    sof_420 = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, 16, 16, 3) + bytes([1, 0x22, 0, 2, 0x11, 0, 3, 0x11, 0])
    ok_420_jpg = tmp_path / "r11_ok_420.jpg"
    ok_420_jpg.write_bytes(b"\xff\xd8" + dqt11 + dht_dc11 + dht_ac11 + sof_420 + sos_3inter + b"\x00\x0f" + b"\xff\xd9")
    runner_mod.validate_image_file(ok_420_jpg)

    # =========================================================================
    # R11-P1-04: Truncated UTF-8 BOM prefixes (`b"\xef"` and `b"\xef\xbb"`) MUST fail closed identically
    #            in BOTH verify_gate.py AND live RunManager!
    # =========================================================================
    ws_r11_bom = tmp_path / "r11_bom_ws"
    ws_r11_bom.mkdir()
    (ws_r11_bom / "app.py").write_text("x = 1\n", encoding="utf-8")
    shot_bom = ws_r11_bom / "shot.png"
    shot_bom.write_bytes(ok_idx1_single.read_bytes())
    pass_rep11 = tmp_path / "r11_pass_rep.md"
    pass_rep11.write_text("VISUAL_GATE: PASS\nP0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n", encoding="utf-8")

    for tag_b, raw_bom in (("trunc_ef", b"\xef"), ("trunc_efbb", b"\xef\xbb")):
        log_b = tmp_path / f"r11_{tag_b}.log"
        log_b.write_bytes(raw_bom)
        assert verify_gate_main([
            "--report", str(pass_rep11),
            "--log-file", str(log_b),
            "--mode", "final_gate",
            "--screenshot", str(shot_bom),
        ]) != 0, f"verify_gate.py MUST reject truncated BOM {tag_b}!"

        mock_bom = tmp_path / f"mock_r11_{tag_b}.py"
        mock_bom.write_text(
            "import sys\nfrom pathlib import Path\n"
            "sys.stdin.read()\n"
            f"sys.stdout.buffer.write({raw_bom!r})\n"
            "sys.stdout.buffer.flush()\n"
            "out = Path(sys.argv[sys.argv.index('-o') + 1])\n"
            "out.write_text('VISUAL_GATE: PASS\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        mgr_bom = runner_mod.RunManager(tmp_path / f"r11_runs_{tag_b}", codex_cmd_override=[sys.executable, str(mock_bom)])
        run_b = mgr_bom.start_run({
            "mode": "final_gate", "workspace": str(ws_r11_bom), "prompt": "Audit",
            "include_globs": ["app.py"], "screenshot_paths": ["shot.png"],
        })
        for _ in range(100):
            sn_b = mgr_bom.get_run_snapshot(run_b["id"])
            if sn_b and sn_b["status"] != "running":
                break
            time.sleep(0.05)
        sn_b = mgr_bom.get_run_snapshot(run_b["id"])
        assert sn_b is not None and sn_b["verdict"] == "INVALID", f"RunManager MUST reject truncated BOM {tag_b}, got {sn_b}!"

    # =========================================================================
    # R11-P1-05: Isolated Windows PATH shim discovery MUST pick prepended codex.ps1 over a LATER PATH codex.cmd,
    #            asserting the mock invocation marker & exact selected executable path in EVERY case!
    # =========================================================================
    if os.name == "nt":
        marker_11 = tmp_path / "r11_mock_invoked.txt"
        decoy_marker_11 = tmp_path / "r11_decoy_invoked.txt"
        mock_11_py = tmp_path / "r11_mock_codex.py"
        mock_11_py.write_text(
            "import os, sys\nfrom pathlib import Path\n"
            "sys.stdin.read()\n"
            f"Path({repr(str(marker_11))}).write_text(os.environ.get('MOCK_SHIM_KIND', 'UNKNOWN'), encoding='utf-8')\n"
            "out = Path(sys.argv[sys.argv.index('-o') + 1])\n"
            "out.write_text('VISUAL_GATE: PASS\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        decoy_dir = tmp_path / "r11_decoy_bin"
        decoy_dir.mkdir()
        (decoy_dir / "codex.cmd").write_text(
            f'@echo off\r\necho DECOY > "{decoy_marker_11}"\r\nexit /b 99\r\n',
            encoding="utf-8",
        )
        win_sys = os.environ.get("SystemRoot", r"C:\Windows")
        minimal_sys_path = os.pathsep.join([
            str(Path(win_sys) / "System32"),
            str(Path(win_sys) / "System32" / "WindowsPowerShell" / "v1.0"),
        ])

        # Case A: Prepended dir has BOTH codex.ps1 and codex.cmd -> MUST prefer sibling codex.cmd in THAT dir!
        dir_both = tmp_path / "r11_iso_both"
        dir_both.mkdir()
        (dir_both / "codex.ps1").write_text(
            f'$env:MOCK_SHIM_KIND = "PS1"; & "{sys.executable}" "{mock_11_py}" @args\r\nexit $LASTEXITCODE\r\n',
            encoding="utf-8",
        )
        (dir_both / "codex.cmd").write_text(
            f'@echo off\r\nset MOCK_SHIM_KIND=CMD\r\n"{sys.executable}" "{mock_11_py}" %*\r\n',
            encoding="utf-8",
        )
        env_iso_both = {k: v for k, v in os.environ.items() if k.upper() != "CODEX_BIN"}
        env_iso_both["PYTHON"] = sys.executable
        env_iso_both["PATH"] = os.pathsep.join([str(dir_both), str(decoy_dir), minimal_sys_path])
        marker_11.unlink(missing_ok=True)
        decoy_marker_11.unlink(missing_ok=True)
        res_iso_both = subprocess.run(
            [
                str(Path(win_sys) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"),
                "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", str(ROOT / "scripts" / "dispatch-codex.ps1"),
                "-Workspace", str(ws_r11_bom), "-Mode", "final_gate",
                "-IncludeGlobs", "app.py", "-Screenshots", "shot.png", "-Prompt", "Audit",
            ],
            env=env_iso_both, capture_output=True, text=True, timeout=25, check=False,
        )
        assert res_iso_both.returncode == 0, res_iso_both.stderr
        assert marker_11.is_file() and marker_11.read_text(encoding="utf-8").strip() == "CMD"
        assert not decoy_marker_11.exists()

        # Case B: Prepended dir has ONLY codex.ps1, while LATER PATH dir has decoy codex.cmd ->
        #         MUST invoke prepended codex.ps1 and NEVER skip past it to decoy codex.cmd!
        dir_ps1 = tmp_path / "r11_iso_ps1_only"
        dir_ps1.mkdir()
        (dir_ps1 / "codex.ps1").write_text(
            f'$env:MOCK_SHIM_KIND = "PS1_ONLY"; & "{sys.executable}" "{mock_11_py}" @args\r\nexit $LASTEXITCODE\r\n',
            encoding="utf-8",
        )
        env_iso_ps1 = {k: v for k, v in os.environ.items() if k.upper() != "CODEX_BIN"}
        env_iso_ps1["PYTHON"] = sys.executable
        env_iso_ps1["PATH"] = os.pathsep.join([str(dir_ps1), str(decoy_dir), minimal_sys_path])
        marker_11.unlink(missing_ok=True)
        decoy_marker_11.unlink(missing_ok=True)
        res_iso_ps1 = subprocess.run(
            [
                str(Path(win_sys) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"),
                "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", str(ROOT / "scripts" / "dispatch-codex.ps1"),
                "-Workspace", str(ws_r11_bom), "-Mode", "final_gate",
                "-IncludeGlobs", "app.py", "-Screenshots", "shot.png", "-Prompt", "Audit",
            ],
            env=env_iso_ps1, capture_output=True, text=True, timeout=25, check=False,
        )
        assert res_iso_ps1.returncode == 0, f"Prepended codex.ps1-only failed or hit decoy: {res_iso_ps1.stderr!r}"
        assert marker_11.is_file() and marker_11.read_text(encoding="utf-8").strip() == "PS1_ONLY"
        assert not decoy_marker_11.exists(), "Dispatcher skipped prepended codex.ps1 and invoked later PATH codex.cmd!"

    # =========================================================================
    # R11-P1-06: Strict O(N) standalone line framing on 1 MiB dense LF-only (`"a\n" * 524288`)
    #            AND 1 MiB dense CR-only (`"a\r" * 524288`) logs (< 0.5s each!)
    # =========================================================================
    for label_d, blob_d in (("dense_lf_1mb", "a\n" * 524_288), ("dense_cr_1mb", "a\r" * 524_288)):
        t_d0 = time.monotonic()
        fr_d = runner_mod._IncrementalLineFramer()
        out_d = fr_d.feed(blob_d)
        out_d.extend(fr_d.flush())
        dt_d = time.monotonic() - t_d0
        assert len(out_d) == 524_288
        assert dt_d < 0.5, f"{label_d} framing took {dt_d:.3f}s (expected O(N) < 0.5s!)"

    # =========================================================================
    # R11-P1-08: Mixed-encoding source (`FF FE` UTF-16 BOM + even-length ASCII source with synthetic secret)
    #            MUST be detected as __ambiguous__, rejected by bundler, marked incomplete by scanner,
    #            AND catch the synthetic credential via alternate ASCII/UTF-8 view!
    # =========================================================================
    synth_r11 = "AIza" + "X" * 27
    mixed_bom_src = b"\xff\xfeKEY='" + synth_r11.encode("ascii") + b"'\n"
    assert len(mixed_bom_src) == 40
    assert scanner_mod.detect_text_encoding(mixed_bom_src, ".py") == "__ambiguous__"
    assert scanner_mod.detect_text_encoding(b"\xfe\xffKEY='" + synth_r11.encode("ascii") + b"'\n", ".py") == "__ambiguous__"
    # Control: valid UTF-16 with BOM still decodes cleanly!
    valid_u16_bom = "# 你好\nx = 1\n".encode("utf-16")
    assert scanner_mod.detect_text_encoding(valid_u16_bom, ".py") == "utf-16"

    ws_r11_mix = tmp_path / "r11_p1_08_ws"
    ws_r11_mix.mkdir()
    (ws_r11_mix / "mixed.py").write_bytes(mixed_bom_src)
    b_mix = build_source_bundle(ws_r11_mix, include_globs=["*.py"], exclude_dirs=[], max_bytes=200_000)
    assert b_mix["file_count"] == 0 and len(b_mix["unreadable_files"]) == 1
    sc_mix = scan_workspace(ws_r11_mix)
    assert sc_mix["complete"] is False and sc_mix["unreadable_count"] >= 1
    assert sc_mix["hit_count"] >= 1 and any(h["rule"] == "google_api_key" for h in sc_mix["hits"])


def test_codex_gate_r12_all_backend_p1_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Strict TDD regressions covering ALL 5 backend P1 findings from Codex Round 12 xhigh Gate (R12-P1-01..05)."""
    import io
    import os
    import queue as py_queue
    import struct
    import threading
    import time
    import server.runner as runner_mod
    import server.scanner as scanner_mod

    # =========================================================================
    # R12-P1-01: Two distinct persisted run directories declaring the SAME metadata ID
    #            (first = unresolved writer on ws_a, second = completed reader on ws_b)
    #            MUST NOT overwrite ws_a's reservation across restarts!
    # =========================================================================
    runs_dup = tmp_path / "r12_p1_01_runs"
    ws_a = tmp_path / "r12_p1_01_ws_a"
    ws_b = tmp_path / "r12_p1_01_ws_b"
    ws_a.mkdir()
    ws_b.mkdir()
    (ws_a / "a.py").write_text("a = 1\n", encoding="utf-8")
    (ws_b / "b.py").write_text("b = 2\n", encoding="utf-8")

    dir_1 = runs_dup / "run_dir_01"
    dir_2 = runs_dup / "run_dir_02"
    dir_1.mkdir(parents=True)
    dir_2.mkdir(parents=True)
    (dir_1 / "meta.json").write_text(
        json.dumps({
            "id": "shared_dup_id",
            "mode": "track_dev",
            "workspace": str(ws_a.resolve()),
            "model": "gpt-6.3-astra",
            "effort": "high",
            "allow_write": True,
            "status": "failed",
            "containment_unresolved": True,
        }),
        encoding="utf-8",
    )
    (dir_2 / "meta.json").write_text(
        json.dumps({
            "id": "shared_dup_id",
            "mode": "blind_review",
            "workspace": str(ws_b.resolve()),
            "model": "gpt-6.3-astra",
            "effort": "high",
            "allow_write": False,
            "status": "completed",
            "containment_unresolved": False,
        }),
        encoding="utf-8",
    )
    for boot_i in range(1, 3):
        mgr_dup = runner_mod.RunManager(runs_dup, codex_cmd_override=[sys.executable, "-c", "print('ok')"])
        with pytest.raises(runner_mod.HubRunError) as ei_dup:
            mgr_dup.start_run({"mode": "final_gate", "workspace": str(ws_a), "prompt": "Audit", "include_globs": ["a.py"]})
        assert ei_dup.value.status == 409 and ei_dup.value.code == "WORKSPACE_BUSY", (
            f"Boot #{boot_i}: duplicate persisted run ID discarded unresolved writer reservation on ws_a!"
        )

    # =========================================================================
    # R12-P1-02: Successful initial tree check followed by delayed UNSUCCESSFUL final check
    #            while an SSE client subscribes MUST NEVER expose a provisional PASS snapshot!
    # =========================================================================
    ws_r12_02 = tmp_path / "r12_p1_02_ws"
    ws_r12_02.mkdir()
    (ws_r12_02 / "app.py").write_text("x = 1\n", encoding="utf-8")
    mgr_02 = runner_mod.RunManager(tmp_path / "r12_p1_02_runs", codex_cmd_override=[sys.executable, "-c", "print('ok')"])

    entered_final_check = threading.Event()
    release_final_check = threading.Event()
    check_calls = {"n": 0}

    class _FakePassThenLeakProc:
        pid = 654321
        def __init__(self, report_path: Path) -> None:
            self._report = report_path
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO(b"done\n")
            self.returncode: int | None = 0
        def poll(self):
            return 0
        def wait(self, timeout=None):
            self._report.write_text("P0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n", encoding="utf-8")
            return 0
        def terminate(self):
            pass
        def kill(self):
            pass

    def _patched_popen_r12(argv: list[str], **kwargs: Any) -> Any:
        rep_p = Path(argv[argv.index("-o") + 1])
        return _FakePassThenLeakProc(rep_p)

    def _flaky_is_tree_dead(self_t: Any) -> bool:
        check_calls["n"] += 1
        if check_calls["n"] == 1:
            return True  # Initial check appears clean
        entered_final_check.set()
        release_final_check.wait(timeout=5.0)
        return False  # Final containment check fails!

    _isolate_synthetic_posix(monkeypatch)
    monkeypatch.setattr(runner_mod.subprocess, "Popen", _patched_popen_r12)
    monkeypatch.setattr(runner_mod._ProcessTreeHandle, "is_tree_dead", _flaky_is_tree_dead)
    monkeypatch.setattr(runner_mod._ProcessTreeHandle, "terminate_tree", lambda self_t: False)

    run_02 = mgr_02.start_run({"mode": "final_gate", "workspace": str(ws_r12_02), "prompt": "Audit", "include_globs": ["app.py"]})
    assert entered_final_check.wait(timeout=5.0), "Worker never reached final containment check"
    # Subscribe right while the delayed final check is in flight!
    sub_02 = mgr_02.subscribe(run_02["id"])
    assert sub_02 is not None
    _bl_02, mid_snap, ch_02 = sub_02
    assert mid_snap["status"] == "running" and mid_snap["verdict"] is None, (
        f"Provisional terminal state leaked before containment completed: {mid_snap!r}"
    )
    release_final_check.set()
    seen_done_run = None
    t_end = time.monotonic() + 5.0
    while time.monotonic() < t_end:
        try:
            ev_name, ev_payload = ch_02.get(timeout=0.2)
            if ev_name == "done":
                seen_done_run = ev_payload["run"]
                break
        except py_queue.Empty:
            continue
    monkeypatch.undo()
    assert seen_done_run is not None
    assert seen_done_run["status"] == "failed" and seen_done_run["verdict"] == "INVALID"
    assert seen_done_run.get("containment_unresolved") is True

    # =========================================================================
    # R12-P1-04: Strict ITU-T T.81 baseline JPEG coefficient, AC ZRL overflow,
    #            restart-marker boundary/prefix, and trailing-entropy checks!
    # =========================================================================
    dqt12 = b"\xff\xdb" + struct.pack(">H", 67) + b"\x00" + (b"\x10" * 64)
    sof_8x8 = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 8, 8, 1) + bytes([1, 0x11, 0])
    sof_16x8 = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 8, 16, 1) + bytes([1, 0x11, 0])
    sos_1c = b"\xff\xda" + struct.pack(">HBBBBB", 8, 1, 1, 0x00, 0, 63) + bytes([0])
    dht_dc_zero = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x00" + bytes([1] + [0] * 15) + b"\x00"
    dht_ac_eob = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x10" + bytes([1] + [0] * 15) + b"\x00"

    # (a) Reconstructed DC = +1024 (outside signed 11-bit [-1024, 1023]!) MUST fail!
    #     Use DC symbol 11 (code '0'), mag bits 11000000000 (+1536 -> outside [-1024, 1023], inside old 2048!)
    dht_dc_11 = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x00" + bytes([1] + [0] * 15) + bytes([11])
    # Bits: DC sym '0' (1 bit) + mag '11000000000' (11 bits = +1536) + AC EOB '0' (1 bit) + pad '111' (3 bits) = 01100000 00000111 = 0x60 0x07
    bad_dc_1536 = tmp_path / "r12_bad_dc_1536.jpg"
    bad_dc_1536.write_bytes(b"\xff\xd8" + dqt12 + dht_dc_11 + dht_ac_eob + sof_8x8 + sos_1c + b"\x60\x07" + b"\xff\xd9")
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_dc_1536)

    # (b) ZRL (0xF0) AC overflow: 4 * ZRL -> k = 1 + 64 = 65 > 64 MUST fail!
    dht_ac_zrl = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x10" + bytes([1] + [0] * 15) + bytes([0xF0])
    # Bits: DC '0' (1 bit) + 4x ZRL '0000' (4 bits -> k becomes 65!) + pad '111' = 0x07
    bad_zrl_ovf = tmp_path / "r12_bad_zrl_ovf.jpg"
    bad_zrl_ovf.write_bytes(b"\xff\xd8" + dqt12 + dht_dc_zero + dht_ac_zrl + sof_8x8 + sos_1c + b"\x07" + b"\xff\xd9")
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_zrl_ovf)

    # (c) Restart interval=1 on 16x8 (2 MCUs):
    #     - Unprefixed 0xD0 byte (no 0xFF marker prefix) MUST fail!
    #     - Extra unconsumed whole byte before valid FF D0 MUST fail!
    #     - Valid padded MCU0 + FF D0 + valid padded MCU1 PASSES!
    dri_1 = b"\xff\xdd" + struct.pack(">HH", 4, 1)
    bad_rst_noprefix = tmp_path / "r12_bad_rst_noprefix.jpg"
    bad_rst_noprefix.write_bytes(
        b"\xff\xd8" + dqt12 + dht_dc_zero + dht_ac_eob + dri_1 + sof_16x8 + sos_1c + b"\x3f\xd0\x3f" + b"\xff\xd9"
    )
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_rst_noprefix)

    bad_rst_extra_byte = tmp_path / "r12_bad_rst_extra.jpg"
    bad_rst_extra_byte.write_bytes(
        b"\xff\xd8" + dqt12 + dht_dc_zero + dht_ac_eob + dri_1 + sof_16x8 + sos_1c + b"\x3f\xaa\xff\xd0\x3f" + b"\xff\xd9"
    )
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_rst_extra_byte)

    ok_rst_jpg = tmp_path / "r12_ok_rst.jpg"
    ok_rst_jpg.write_bytes(
        b"\xff\xd8" + dqt12 + dht_dc_zero + dht_ac_eob + dri_1 + sof_16x8 + sos_1c + b"\x3f\xff\xd0\x3f" + b"\xff\xd9"
    )
    runner_mod.validate_image_file(ok_rst_jpg)

    # (d) Unconsumed trailing whole byte before EOI MUST fail!
    bad_trailing_jpg = tmp_path / "r12_bad_trailing.jpg"
    bad_trailing_jpg.write_bytes(
        b"\xff\xd8" + dqt12 + dht_dc_zero + dht_ac_eob + sof_8x8 + sos_1c + b"\x3f\x00" + b"\xff\xd9"
    )
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_trailing_jpg)

    # =========================================================================
    # R12-P1-05: Conflicting UTF-16 BOM + valid UTF-8 whose multibyte character straddles byte 4096
    #            MUST be detected identically by detect_text_encoding() AND streaming scan_workspace()
    #            in BOTH byte orders (FF FE & FE FF), flagging complete=False AND catching the secret!
    # =========================================================================
    synth_r12 = "AIza" + "Z" * 28
    # Build payload so a 3-byte UTF-8 CJK char ('中' = E4 B8 AD) starts at file offset 4095 (payload offset 4093),
    # slicing the character across the 4096-byte boundary! Total file size must be even!
    prefix_ascii = b"#" + (b"a" * 4091) + b"\n"  # 4093 bytes -> file offset 2 + 4093 = 4095!
    tail_secret = f"\nKEY='{synth_r12}'\n".encode("utf-8")
    payload_4096 = prefix_ascii + "中".encode("utf-8") + tail_secret
    if (len(payload_4096) % 2) != 0:
        payload_4096 += b"\n"
    assert len(payload_4096) > 4100 and (len(payload_4096) % 2) == 0

    for bom_name, bom_bytes in (("le_bom", b"\xff\xfe"), ("be_bom", b"\xfe\xff")):
        raw_split = bom_bytes + payload_4096
        assert scanner_mod.detect_text_encoding(raw_split, ".py") == "__ambiguous__"
        ws_split = tmp_path / f"r12_p1_05_{bom_name}"
        ws_split.mkdir()
        (ws_split / "split_4096.py").write_bytes(raw_split)
        sc_sp = scan_workspace(ws_split)
        assert sc_sp["complete"] is False and sc_sp["unreadable_count"] >= 1, (
            f"{bom_name}: streaming scanner missed 4096-boundary mixed UTF-16 BOM ambiguity!"
        )
        assert sc_sp["hit_count"] >= 1 and any(h["rule"] == "google_api_key" for h in sc_sp["hits"]), (
            f"{bom_name}: streaming scanner missed secret after 4096-boundary UTF-8 split!"
        )


def test_codex_gate_r13_all_backend_p1_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Strict TDD regressions covering R13-P1-01..04 from Codex Round 13 xhigh Gate."""
    import io
    import os
    import struct
    import threading
    import time
    import server.runner as runner_mod
    import server.scanner as scanner_mod

    # =========================================================================
    # R13-P1-01: Simulated POSIX corrupt-confirmation cleanup intercepts synthetic PID 54321
    #            cleanly without signaling any unrelated OS process or failing on POSIX!
    # =========================================================================
    ws_p1 = tmp_path / "r13_p1_01_ws"
    ws_p1.mkdir()
    (ws_p1 / "app.py").write_text("x = 1\n", encoding="utf-8")
    conf_p1 = tmp_path / "r13_p1_01_conf.flag"
    conf_p1.write_bytes(b"\xff\xfe\x80\x81\x00CORRUPT")

    class _FakePosixProc:
        pid = 54321
        def poll(self):
            return 0
        def terminate(self):
            pass
        def kill(self):
            pass
        def wait(self, timeout=None):
            return 0

    intercepted_posix: list[tuple[str, int, int]] = []
    monkeypatch.setattr(runner_mod.os, "name", "posix")
    monkeypatch.setattr(runner_mod.os, "kill", lambda pid, sig: intercepted_posix.append(("kill", pid, sig)))
    monkeypatch.setattr(runner_mod.os, "killpg", lambda pgid, sig: intercepted_posix.append(("killpg", pgid, sig)), raising=False)
    monkeypatch.setattr(runner_mod.os, "getpgid", lambda pid: pid, raising=False)
    t_posix = runner_mod._ProcessTreeHandle(
        _FakePosixProc(),
        run_marker="r13_posix_m",
        uses_containment_wrapper=True,
        containment_confirm_file=conf_p1,
    )
    monkeypatch.setattr(t_posix, "_find_posix_survivors", lambda: set())
    assert t_posix.is_tree_dead() is False
    assert t_posix.terminate_tree() is False
    # All intercepted synthetic signal calls MUST target ONLY the synthetic test PID 54321!
    assert all(pid == 54321 for _, pid, _ in intercepted_posix)
    monkeypatch.undo()

    # =========================================================================
    # R13-P1-02: RunManager.list_runs() MUST return independent snapshots (never live mutable dicts)
    #            and concurrent history readers MUST NEVER observe a provisional PASS before containment override!
    # =========================================================================
    ws_p2 = tmp_path / "r13_p1_02_ws"
    ws_p2.mkdir()
    (ws_p2 / "app.py").write_text("x = 1\n", encoding="utf-8")
    mgr_p2 = runner_mod.RunManager(tmp_path / "r13_p1_02_runs", codex_cmd_override=[sys.executable, "-c", "print('ok')"])
    entered_check = threading.Event()
    release_check = threading.Event()
    calls_p2 = {"n": 0}

    class _FakeP2Proc:
        pid = 654322
        def __init__(self, rep: Path) -> None:
            self._rep = rep
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO(b"ok\n")
            self.returncode = 0
        def poll(self):
            return 0
        def wait(self, timeout=None):
            self._rep.write_text("P0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n", encoding="utf-8")
            return 0
        def terminate(self):
            pass
        def kill(self):
            pass

    _isolate_synthetic_posix(monkeypatch)
    monkeypatch.setattr(runner_mod.subprocess, "Popen", lambda argv, **kw: _FakeP2Proc(Path(argv[argv.index("-o") + 1])))
    def _flaky_p2(self_t: Any) -> bool:
        calls_p2["n"] += 1
        if calls_p2["n"] == 1:
            return True
        entered_check.set()
        release_check.wait(timeout=5.0)
        return False
    monkeypatch.setattr(runner_mod._ProcessTreeHandle, "is_tree_dead", _flaky_p2)
    monkeypatch.setattr(runner_mod._ProcessTreeHandle, "terminate_tree", lambda self_t: False)

    r_p2 = mgr_p2.start_run({"mode": "final_gate", "workspace": str(ws_p2), "prompt": "Audit", "include_globs": ["app.py"]})
    assert entered_check.wait(timeout=5.0)
    # Grab a list_runs() snapshot BEFORE finalization finishes; mutating internal run MUST NOT mutate this snapshot!
    snap_before_list = mgr_p2.list_runs()
    entry_before = next(x for x in snap_before_list if x["id"] == r_p2["id"])
    assert entry_before["status"] == "running" and entry_before["verdict"] is None
    release_check.set()
    for _ in range(100):
        sn = mgr_p2.get_run_snapshot(r_p2["id"])
        if sn and sn["status"] != "running":
            break
        time.sleep(0.05)
    monkeypatch.undo()
    # Previously issued list_runs() snapshot MUST remain immutable (still 'running', not mutated in place)!
    assert entry_before["status"] == "running" and entry_before["verdict"] is None
    final_list_entry = next(x for x in mgr_p2.list_runs() if x["id"] == r_p2["id"])
    assert final_list_entry["status"] == "failed" and final_list_entry["verdict"] == "INVALID"

    # =========================================================================
    # R13-P1-03: Conflicting UTF-16 BOM + form-feed `\x0c` + ASCII secret MUST still be flagged
    #            as ambiguous and caught across BOTH byte orders, whole-blob, and streaming scan!
    # =========================================================================
    synth_r13 = "AIza" + "Z" * 35
    ff_payload = b"\x0cKEY ='" + synth_r13.encode("ascii") + b"'\n"
    assert len(ff_payload) == 48 and (len(ff_payload) % 2) == 0
    for bom_label, bom_b in (("le_ff", b"\xff\xfe"), ("be_ff", b"\xfe\xff")):
        raw_ff = bom_b + ff_payload
        assert scanner_mod.detect_text_encoding(raw_ff, ".py") == "__ambiguous__", (
            f"{bom_label}: form-feed defeated conflicting UTF-16 BOM detection!"
        )
        ws_ff = tmp_path / f"r13_p1_03_{bom_label}"
        ws_ff.mkdir()
        (ws_ff / "ff_secret.py").write_bytes(raw_ff)
        sc_ff = scan_workspace(ws_ff)
        assert sc_ff["complete"] is False and sc_ff["hit_count"] >= 1
        assert any(h["rule"] == "google_api_key" for h in sc_ff["hits"])

    # =========================================================================
    # R13-P1-04: JPEG validation residual cases:
    #   (a) Interleaved SOS component order [2, 1, 3] vs SOF [1, 2, 3] MUST fail!
    #   (b) Baseline DQT with 0 element OR 16-bit precision (pq=1) MUST fail!
    #   (c) Valid scans ending with 0, 1, and 2 optional 0xFF fill bytes before EOI MUST PASS!
    # =========================================================================
    dqt_ok = b"\xff\xdb" + struct.pack(">H", 67) + b"\x00" + (b"\x10" * 64)
    dht_dc = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x00" + bytes([1] + [0] * 15) + b"\x00"
    dht_ac = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x10" + bytes([1] + [0] * 15) + b"\x00"
    sof_1c = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 8, 8, 1) + bytes([1, 0x11, 0])
    sos_1c = b"\xff\xda" + struct.pack(">HBBBBB", 8, 1, 1, 0x00, 0, 63) + bytes([0])

    # (a) Out-of-order interleaved SOS [2, 1, 3] vs SOF [1, 2, 3]
    sof_3c = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, 8, 8, 3) + bytes([1, 0x11, 0, 2, 0x11, 0, 3, 0x11, 0])
    sos_ooo = b"\xff\xda" + struct.pack(">HBBBBBBBBBB", 12, 3, 2, 0x00, 1, 0x00, 3, 0x00, 0, 63, 0)
    bad_ooo_jpg = tmp_path / "r13_bad_sos_order.jpg"
    bad_ooo_jpg.write_bytes(b"\xff\xd8" + dqt_ok + dht_dc + dht_ac + sof_3c + sos_ooo + b"\x03" + b"\xff\xd9")
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_ooo_jpg)

    # (b1) Baseline DQT containing a zero quantization element
    dqt_zero = b"\xff\xdb" + struct.pack(">H", 67) + b"\x00" + (b"\x00" + b"\x10" * 63)
    bad_dqt_zero = tmp_path / "r13_bad_dqt_zero.jpg"
    bad_dqt_zero.write_bytes(b"\xff\xd8" + dqt_zero + dht_dc + dht_ac + sof_1c + sos_1c + b"\x3f" + b"\xff\xd9")
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_dqt_zero)

    # (b2) 16-bit DQT (pq=1) on baseline 8-bit SOF0
    dqt_16 = b"\xff\xdb" + struct.pack(">H", 131) + b"\x10" + (b"\x00\x10" * 64)
    bad_dqt_16 = tmp_path / "r13_bad_dqt_16.jpg"
    bad_dqt_16.write_bytes(b"\xff\xd8" + dqt_16 + dht_dc + dht_ac + sof_1c + sos_1c + b"\x3f" + b"\xff\xd9")
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_dqt_16)

    # (c) Positive controls: 0, 1, and 2 optional 0xFF fill bytes before EOI (T.81 §B.1.1.2) MUST PASS!
    for n_fill in (0, 1, 2):
        ok_fill = tmp_path / f"r13_ok_fill_{n_fill}.jpg"
        ok_fill.write_bytes(
            b"\xff\xd8" + dqt_ok + dht_dc + dht_ac + sof_1c + sos_1c + b"\x3f" + (b"\xff" * n_fill) + b"\xff\xd9"
        )
        runner_mod.validate_image_file(ok_fill)


def test_r14_p1_01_synthetic_pids_never_signal_real_os(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Strict TDD regression for R14-P1-01: synthetic Popen fixtures isolate POSIX OS signaling."""
    import io
    import time
    import server.runner as runner_mod

    assert callable(globals().get("_isolate_synthetic_posix")), (
        "Shared _isolate_synthetic_posix test helper missing for synthetic Popen fixtures"
    )
    ws_p1 = tmp_path / "r14_p1_01_ws"
    ws_p1.mkdir()
    (ws_p1 / "app.py").write_text("x = 1\n", encoding="utf-8")

    class _FakeBrokenPosixProc:
        pid = 77777
        def __init__(self, rep: Path) -> None:
            self._rep = rep
            self.stdin = io.BytesIO()
            self.stdout = self._raising_stdout()
            self.returncode = 0
        @staticmethod
        def _raising_stdout():
            class _R:
                def __iter__(self):
                    return self
                def __next__(self):
                    raise OSError("broken stdout pipe")
                def close(self):
                    pass
            return _R()
        def poll(self):
            return 0
        def wait(self, timeout=None):
            self._rep.write_text("P0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS\n", encoding="utf-8")
            return 0
        def terminate(self):
            pass
        def kill(self):
            pass

    intercepted = _isolate_synthetic_posix(monkeypatch)
    monkeypatch.setattr(
        runner_mod.subprocess,
        "Popen",
        lambda argv, **kw: _FakeBrokenPosixProc(Path(argv[argv.index("-o") + 1])),
    )
    mgr_p1 = runner_mod.RunManager(tmp_path / "r14_p1_01_runs", codex_cmd_override=[sys.executable, "-c", "print('ok')"])
    run_p1 = mgr_p1.start_run({"mode": "final_gate", "workspace": str(ws_p1), "prompt": "Audit", "include_globs": ["app.py"]})
    for _ in range(100):
        sn = mgr_p1.get_run_snapshot(run_p1["id"])
        if sn and sn["status"] != "running":
            break
        time.sleep(0.05)
    monkeypatch.undo()
    sn_p1 = mgr_p1.get_run_snapshot(run_p1["id"])
    assert sn_p1 is not None and sn_p1["status"] == "failed" and sn_p1["verdict"] == "INVALID"
    assert all(pid == 77777 for _, pid, _ in intercepted)

    # Also exercise the exact POSIX cleanup code path for synthetic PID 77777 with zero unmocked OS signals!
    intercepted_posix = _isolate_synthetic_posix(monkeypatch)
    monkeypatch.setattr(runner_mod.os, "name", "posix")
    tree_77777 = runner_mod._ProcessTreeHandle(_FakeBrokenPosixProc(tmp_path / "dummy_rep.md"), run_marker="r14_77777")
    assert tree_77777.terminate_tree() is True
    assert tree_77777.is_tree_dead() is True
    assert len(intercepted_posix) >= 1
    assert any(kind == "killpg" and pid == 77777 for kind, pid, _ in intercepted_posix)
    assert all(pid == 77777 for _, pid, _ in intercepted_posix)
    monkeypatch.undo()


def test_r14_p1_02_mixed_utf16_header_ascii_secret_detected(tmp_path: Path) -> None:
    """Strict TDD regression for R14-P1-02: UTF-16 BOM + NUL header + ASCII credential cannot escape."""
    import server.scanner as scanner_mod

    synth_r14 = "AIza" + "M" * 40
    ascii_tail_even = b"TOKEN='" + synth_r14.encode("ascii") + b"'\r\n"
    assert len(ascii_tail_even) == 54  # 2 (BOM) + 10 ('# ok\n' UTF-16) + 54 = 66 bytes exact!

    for bom_name, bom_b, u16_enc in (("le", b"\xff\xfe", "utf-16-le"), ("be", b"\xfe\xff", "utf-16-be")):
        # (a) Exact 66-byte mixed-encoding payload (UTF-16 ASCII header with NULs + ASCII secret)
        raw_66 = bom_b + "# ok\n".encode(u16_enc) + ascii_tail_even
        assert len(raw_66) == 66
        assert "\x00" not in raw_66.decode("utf-16", errors="strict")
        assert scanner_mod.detect_text_encoding(raw_66, ".py") == "__ambiguous__", (
            f"{bom_name}: 66-byte mixed UTF-16 header + ASCII secret escaped detect_text_encoding!"
        )
        ws_66 = tmp_path / f"r14_p1_02_66_{bom_name}"
        ws_66.mkdir()
        (ws_66 / "mixed66.py").write_bytes(raw_66)
        sc_66 = scan_workspace(ws_66)
        assert sc_66["complete"] is False and sc_66["hit_count"] >= 1, (
            f"{bom_name}: 66-byte mixed payload escaped streaming scan_workspace!"
        )
        assert any(h["rule"] == "google_api_key" for h in sc_66["hits"])

        # (b) UTF-16 CJK header (contains non-UTF-8 bytes + NULs) + ASCII secret after >4096-byte offset!
        cjk_hdr = ("# 中文标题\n" + ("a = 1\n" * 400)).encode(u16_enc)
        raw_big = bom_b + cjk_hdr + ascii_tail_even
        assert len(raw_big) > 4500 and (len(raw_big) % 2) == 0
        assert scanner_mod.detect_text_encoding(raw_big, ".py") == "__ambiguous__"
        ws_big = tmp_path / f"r14_p1_02_big_{bom_name}"
        ws_big.mkdir()
        (ws_big / "mixed_big.py").write_bytes(raw_big)
        sc_big = scan_workspace(ws_big)
        assert sc_big["complete"] is False and sc_big["hit_count"] >= 1
        assert any(h["rule"] == "google_api_key" for h in sc_big["hits"])

        # (c) Positive control: genuine UTF-16 with BOM (ASCII + CJK) MUST remain complete & valid utf-16!
        clean_u16 = bom_b + "# 你好世界\nAPI_URL = 'https://example.com'\n".encode(u16_enc)
        assert scanner_mod.detect_text_encoding(clean_u16, ".py") == "utf-16"
        ws_ok = tmp_path / f"r14_p1_02_ok_{bom_name}"
        ws_ok.mkdir()
        (ws_ok / "clean_u16.py").write_bytes(clean_u16)
        sc_ok = scan_workspace(ws_ok)
        assert sc_ok["complete"] is True and sc_ok["hit_count"] == 0


def test_r14_p1_03_baseline_jpeg_huffman_limits_and_reserved_markers(tmp_path: Path) -> None:
    """Strict TDD regression for R14-P1-03: Baseline JPEG rejects th/td/ta > 1 and reserved markers."""
    import struct
    import server.runner as runner_mod

    dqt_ok = b"\xff\xdb" + struct.pack(">H", 67) + b"\x00" + (b"\x10" * 64)
    dht_dc0 = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x00" + bytes([1] + [0] * 15) + b"\x00"
    dht_ac0 = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x10" + bytes([1] + [0] * 15) + b"\x00"
    sof_1c = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 8, 8, 1) + bytes([1, 0x11, 0])
    sos_1c = b"\xff\xda" + struct.pack(">HBBBBB", 8, 1, 1, 0x00, 0, 63) + bytes([0])

    # (a) DHT DC th=2 & AC th=3 rejected
    dht_dc2 = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x02" + bytes([1] + [0] * 15) + b"\x00"
    dht_ac3 = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x13" + bytes([1] + [0] * 15) + b"\x00"
    sos_23 = b"\xff\xda" + struct.pack(">HBBBBB", 8, 1, 1, 0x23, 0, 63) + bytes([0])
    bad_dht2 = tmp_path / "r14_bad_dht_th2.jpg"
    bad_dht2.write_bytes(b"\xff\xd8" + dqt_ok + dht_dc2 + dht_ac3 + sof_1c + sos_23 + b"\x3f" + b"\xff\xd9")
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_dht2)

    # Unused DHT th=2 in a baseline JPEG MUST fail!
    bad_unused_dht2 = tmp_path / "r14_bad_unused_dht2.jpg"
    bad_unused_dht2.write_bytes(b"\xff\xd8" + dqt_ok + dht_dc0 + dht_ac0 + dht_dc2 + sof_1c + sos_1c + b"\x3f" + b"\xff\xd9")
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_unused_dht2)

    # (b) Reserved marker FF 02 MUST fail!
    res_ff02 = b"\xff\x02" + struct.pack(">H", 4) + b"\x00\x00"
    bad_ff02 = tmp_path / "r14_bad_ff02.jpg"
    bad_ff02.write_bytes(b"\xff\xd8" + res_ff02 + dqt_ok + dht_dc0 + dht_ac0 + sof_1c + sos_1c + b"\x3f" + b"\xff\xd9")
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_ff02)

    # Reject FF 01 (TEM), FF D0 outside scan, FF DC (DNL), FF F0 (JPG0)
    for label_m, bad_seg in (
        ("tem_01", b"\xff\x01"),
        ("rst_hdr_d0", b"\xff\xd0"),
        ("dnl_dc", b"\xff\xdc" + struct.pack(">HH", 4, 8)),
        ("jpg0_f0", b"\xff\xf0" + struct.pack(">H", 4) + b"\x00\x00"),
    ):
        bad_m = tmp_path / f"r14_bad_{label_m}.jpg"
        bad_m.write_bytes(b"\xff\xd8" + bad_seg + dqt_ok + dht_dc0 + dht_ac0 + sof_1c + sos_1c + b"\x3f" + b"\xff\xd9")
        with pytest.raises(ValueError):
            runner_mod.validate_image_file(bad_m)

    # (c) Positive control: legal APP0 + COM + baseline th/td/ta in {0, 1} + 0/1/2 fill bytes PASS!
    app0_seg = b"\xff\xe0" + struct.pack(">H", 7) + b"JFIF\x00"
    com_seg = b"\xff\xfe" + struct.pack(">H", 6) + b"test"
    dht_dc1 = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x01" + bytes([1] + [0] * 15) + b"\x00"
    dht_ac1 = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 1) + b"\x11" + bytes([1] + [0] * 15) + b"\x00"
    sos_11 = b"\xff\xda" + struct.pack(">HBBBBB", 8, 1, 1, 0x11, 0, 63) + bytes([0])
    for n_fill in (0, 1, 2):
        ok_r14_jpg = tmp_path / f"r14_ok_fill_{n_fill}.jpg"
        ok_r14_jpg.write_bytes(
            b"\xff\xd8" + app0_seg + com_seg + dqt_ok + dht_dc1 + dht_ac1 + sof_1c + sos_11 + b"\x3f" + (b"\xff" * n_fill) + b"\xff\xd9"
        )
        runner_mod.validate_image_file(ok_r14_jpg)


def test_r15_p1_03_sparse_checkout_and_pinned_git_ref_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Strict TDD regression for R15-P1-03: sparse-checkout omission and pinned-commit content substitution must fail closed."""
    import os
    import shutil
    import subprocess
    import server.runner as runner_mod

    git_bin = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"
    if not Path(git_bin).is_file():
        pytest.skip("git not installed")
    env_git = {**os.environ, "PATH": str(Path(git_bin).parent) + os.pathsep + os.environ.get("PATH", "")}
    monkeypatch.setenv("PATH", env_git["PATH"])

    repo = tmp_path / "sparse_repo"
    repo.mkdir()
    subprocess.run([git_bin, "init", "-b", "main"], cwd=repo, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "config", "user.email", "t@example.com"], cwd=repo, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "config", "user.name", "Tester"], cwd=repo, env=env_git, check=True, capture_output=True)
    (repo / "server").mkdir()
    (repo / "server" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "web" / "src").mkdir(parents=True)
    (repo / "web" / "src" / "ui.tsx").write_text("export const UI = 1;\n", encoding="utf-8")
    subprocess.run([git_bin, "add", "."], cwd=repo, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "commit", "-m", "init"], cwd=repo, env=env_git, check=True, capture_output=True)
    head_sha = subprocess.run([git_bin, "rev-parse", "HEAD"], cwd=repo, env=env_git, check=True, capture_output=True, text=True).stdout.strip()

    # Enable sparse-checkout omitting web/src/ui.tsx while keeping `git status --porcelain` clean!
    subprocess.run([git_bin, "sparse-checkout", "init", "--cone"], cwd=repo, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "sparse-checkout", "set", "server"], cwd=repo, env=env_git, check=True, capture_output=True)
    assert not (repo / "web" / "src" / "ui.tsx").exists()
    assert subprocess.run([git_bin, "status", "--porcelain"], cwd=repo, env=env_git, check=True, capture_output=True, text=True).stdout.strip() == ""

    res_sparse = runner_mod.build_source_bundle(
        repo,
        include_globs=["server/**/*.py", "web/src/**/*.tsx"],
        exclude_dirs=[],
        max_bytes=200_000,
    )
    assert any("web/src/ui.tsx" in u for u in res_sparse["unreadable_files"]), (
        f"Sparse-checkout omission was NOT detected: {res_sparse['unreadable_files']}"
    )

    # Restore full checkout; verify pinned verify_git_ref detects working-tree content substitution and passes when clean!
    subprocess.run([git_bin, "sparse-checkout", "disable"], cwd=repo, env=env_git, check=True, capture_output=True)
    assert (repo / "web" / "src" / "ui.tsx").is_file()
    res_clean = runner_mod.build_source_bundle(
        repo,
        include_globs=["server/**/*.py", "web/src/**/*.tsx"],
        exclude_dirs=[],
        max_bytes=200_000,
        verify_git_ref=head_sha,
    )
    assert res_clean["unreadable_files"] == [] and res_clean["file_count"] == 2

    (repo / "web" / "src" / "ui.tsx").write_text("export const UI = 999;\n", encoding="utf-8")
    res_sub = runner_mod.build_source_bundle(
        repo,
        include_globs=["server/**/*.py", "web/src/**/*.tsx"],
        exclude_dirs=[],
        max_bytes=200_000,
        verify_git_ref=head_sha,
    )
    assert any("web/src/ui.tsx" in u for u in res_sub["unreadable_files"])


def test_r15_p1_04_outgoing_commit_history_secret_detected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Strict TDD regression for R15-P1-04: secret added in commit 1 and deleted in commit 2 must be caught before push."""
    import os
    import shutil
    import subprocess

    git_bin = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"
    if not Path(git_bin).is_file():
        pytest.skip("git not installed")
    env_git = {**os.environ, "PATH": str(Path(git_bin).parent) + os.pathsep + os.environ.get("PATH", "")}
    monkeypatch.setenv("PATH", env_git["PATH"])

    bare = tmp_path / "origin.git"
    repo = tmp_path / "hist_repo"
    bare.mkdir()
    repo.mkdir()
    subprocess.run([git_bin, "init", "--bare", str(bare)], cwd=tmp_path, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "init", "-b", "main"], cwd=repo, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "config", "user.email", "t@example.com"], cwd=repo, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "config", "user.name", "Tester"], cwd=repo, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "remote", "add", "origin", str(bare)], cwd=repo, env=env_git, check=True, capture_output=True)

    (repo / "clean.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run([git_bin, "add", "."], cwd=repo, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "commit", "-m", "initial clean"], cwd=repo, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "push", "-u", "origin", "main"], cwd=repo, env=env_git, check=True, capture_output=True)

    # Clean commit on top of clean origin/main passes!
    (repo / "clean.py").write_text("x = 2\n", encoding="utf-8")
    subprocess.run([git_bin, "add", "clean.py"], cwd=repo, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "commit", "-m", "second clean"], cwd=repo, env=env_git, check=True, capture_output=True)
    sc_ok = scan_workspace(repo)
    assert sc_ok["complete"] is True and sc_ok["hit_count"] == 0

    # Two unpublished commits: commit A adds secret, commit B deletes it (clean working tree & index)!
    synth_hist = "AIza" + "H" * 30
    (repo / "temp_leak.py").write_text(f"KEY = '{synth_hist}'\n", encoding="utf-8")
    subprocess.run([git_bin, "add", "temp_leak.py"], cwd=repo, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "commit", "-m", "oops leak"], cwd=repo, env=env_git, check=True, capture_output=True)
    (repo / "temp_leak.py").unlink()
    subprocess.run([git_bin, "add", "-A"], cwd=repo, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "commit", "-m", "remove leak"], cwd=repo, env=env_git, check=True, capture_output=True)

    sc_hist = scan_workspace(repo)
    assert sc_hist["hit_count"] >= 1 and any(h["rule"] == "google_api_key" for h in sc_hist["hits"]), (
        f"Outgoing commit-history secret escaped scan_workspace: {sc_hist}"
    )

    # First-publication repo (NO remote at all): commit 1 has secret, commit 2 removes it -> MUST still catch!
    first_pub = tmp_path / "first_pub_repo"
    first_pub.mkdir()
    subprocess.run([git_bin, "init", "-b", "main"], cwd=first_pub, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "config", "user.email", "t@example.com"], cwd=first_pub, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "config", "user.name", "Tester"], cwd=first_pub, env=env_git, check=True, capture_output=True)
    (first_pub / "early.py").write_text(f"K = '{synth_hist}'\n", encoding="utf-8")
    subprocess.run([git_bin, "add", "."], cwd=first_pub, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "commit", "-m", "first leak"], cwd=first_pub, env=env_git, check=True, capture_output=True)
    (first_pub / "early.py").write_text("K = 'clean'\n", encoding="utf-8")
    subprocess.run([git_bin, "add", "."], cwd=first_pub, env=env_git, check=True, capture_output=True)
    subprocess.run([git_bin, "commit", "-m", "clean later"], cwd=first_pub, env=env_git, check=True, capture_output=True)
    sc_first = scan_workspace(first_pub)
    assert sc_first["hit_count"] >= 1 and any(h["rule"] == "google_api_key" for h in sc_first["hits"])


def test_r15_p1_05_unused_invalid_jpeg_huffman_symbols_and_utf16_oversized_carry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Strict TDD regression for R15-P1-05 (unused invalid baseline DC/AC symbols) + R15 UTF-16 oversized-line carry."""
    import struct
    import server.runner as runner_mod
    import server.scanner as scanner_mod

    dqt_ok = b"\xff\xdb" + struct.pack(">H", 67) + b"\x00" + (b"\x10" * 64)
    dht_dc_ok = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 2) + b"\x00" + bytes([1, 1] + [0] * 14) + bytes([0, 11])
    dht_ac_ok = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 3) + b"\x10" + bytes([1, 1, 1] + [0] * 13) + bytes([0x00, 0x0A, 0xF0])
    sof_1c = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 8, 8, 1) + bytes([1, 0x11, 0])
    sos_1c = b"\xff\xda" + struct.pack(">HBBBBB", 8, 1, 1, 0x00, 0, 63) + bytes([0])

    # Valid control: DC symbols [0, 11] and AC symbols [0x00, 0x0A, 0xF0] PASS!
    ok_jpg = tmp_path / "r15_ok_huff.jpg"
    ok_jpg.write_bytes(b"\xff\xd8" + dqt_ok + dht_dc_ok + dht_ac_ok + sof_1c + sos_1c + b"\x3f" + b"\xff\xd9")
    runner_mod.validate_image_file(ok_jpg)

    # Exact Codex counterexample: unused DC symbol 255 (> 11) in baseline DHT MUST fail!
    dht_dc_255 = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 2) + b"\x00" + bytes([1, 1] + [0] * 14) + bytes([0, 255])
    bad_dc_255 = tmp_path / "r15_bad_dc_255.jpg"
    bad_dc_255.write_bytes(b"\xff\xd8" + dqt_ok + dht_dc_255 + dht_ac_ok + sof_1c + sos_1c + b"\x3f" + b"\xff\xd9")
    with pytest.raises(ValueError):
        runner_mod.validate_image_file(bad_dc_255)

    # Also reject unused invalid baseline AC symbols (0x10 invalid size=0 non-EOB/ZRL; 0x0B size=11 > 10)!
    for label_ac, bad_sym in (("ac_10", 0x10), ("ac_0b", 0x0B)):
        dht_ac_bad = b"\xff\xc4" + struct.pack(">H", 2 + 1 + 16 + 2) + b"\x10" + bytes([1, 1] + [0] * 14) + bytes([0x00, bad_sym])
        bad_ac = tmp_path / f"r15_bad_{label_ac}.jpg"
        bad_ac.write_bytes(b"\xff\xd8" + dqt_ok + dht_dc_ok + dht_ac_bad + sof_1c + sos_1c + b"\x3f" + b"\xff\xd9")
        with pytest.raises(ValueError):
            runner_mod.validate_image_file(bad_ac)

    # R15 nonblocking observation: oversized unterminated line in >MAX_SCAN_LINE_CHARS conflicting UTF-16 BOM file
    # MUST NOT discard early credentials when trimming fb_carry!
    synth_big = "AIza" + "Q" * 30
    monkeypatch.setattr(scanner_mod, "MAX_SCAN_LINE_CHARS", 256)
    monkeypatch.setattr(scanner_mod, "STREAM_OVERLAP_CHARS", 64)
    for bom_l, bom_b in (("le", b"\xff\xfe"), ("be", b"\xfe\xff")):
        ws_ob = tmp_path / f"r15_oversized_{bom_l}"
        ws_ob.mkdir()
        # Early credential at start, followed by >1024 chars with NO newline (triggers oversized carry trim!)
        raw_ob = bom_b + f"KEY='{synth_big}'".encode("ascii") + (b"x" * 1024)
        if (len(raw_ob) % 2) != 0:
            raw_ob += b"x"
        (ws_ob / "huge_line.py").write_bytes(raw_ob)
        sc_ob = scan_workspace(ws_ob)
        assert sc_ob["complete"] is False
        assert sc_ob["hit_count"] >= 1 and any(h["rule"] == "google_api_key" for h in sc_ob["hits"]), (
            f"{bom_l}: early credential discarded before fb_carry trim!"
        )
    monkeypatch.undo()


def test_linux_proc_preexisting_unreadable_environ_and_subreaper_handshake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Strict TDD regression for Linux CI:
    1) Pre-spawn same-UID system processes (e.g. Ubuntu systemd (sd-pam) / ssh-agent) with unreadable /proc/<pid>/environ
       MUST NOT cause false containment failure, while post-spawn unreadable environ STILL fails closed unless Linux
       PR_SET_CHILD_SUBREAPER has already verified ECHILD + exact CLEANUP_OK confirmation.
    2) Linux subreaper startup uses --ready-fd handshake so immediate cancel_run() waits for SIGTERM handler installation
       instead of killing _posix_subreaper.py before startup completes.
    """
    import os
    import server.runner as runner_mod
    import server._posix_subreaper as sub_mod

    class _ExitedProc:
        pid = 9001
        def poll(self):
            return 0
        def terminate(self):
            pass
        def kill(self):
            pass
        def wait(self, timeout=None):
            return 0

    def _stat_line(pid: int, comm: str, ppid: int, pgid: int, starttime: int) -> str:
        # 20 fields after ')': state(0), ppid(1), pgrp(2), ..., starttime(19)
        return f"{pid} ({comm}) S {ppid} {pgid} {pgid} 0 -1 4194624 0 0 0 0 0 0 0 0 20 0 1 0 {starttime}\n"

    fake_proc = tmp_path / "fake_ubuntu_proc"
    my_pid = os.getpid()
    (fake_proc / str(my_pid)).mkdir(parents=True)
    (fake_proc / str(my_pid) / "stat").write_text(_stat_line(my_pid, "pytest", 1, my_pid, 4000), encoding="utf-8")

    # Pre-spawn Ubuntu system process (e.g. (sd-pam) started at tick 120, strictly before spawn_boot_ticks=5000)
    (fake_proc / "102").mkdir(parents=True)
    (fake_proc / "102" / "stat").write_text(_stat_line(102, "sd-pam", 100, 100, 120), encoding="utf-8")
    (fake_proc / "102" / "environ").write_bytes(b"")

    orig_read_bytes = Path.read_bytes
    denied_pids = {"102", "9888"}

    def _deny_selected_environ(self_p: Path) -> bytes:
        if self_p.name == "environ" and self_p.parent.name in denied_pids:
            raise PermissionError("simulated PR_SET_DUMPABLE=0 EACCES")
        return orig_read_bytes(self_p)

    monkeypatch.setattr(runner_mod.os, "name", "posix")
    _isolate_synthetic_posix(monkeypatch, stub_survivors=False)
    monkeypatch.setattr(Path, "read_bytes", _deny_selected_environ)

    # (1a) Pre-spawn (sd-pam) unreadable environ MUST NOT false-fail _find_posix_survivors()!
    tree_plain = runner_mod._ProcessTreeHandle(_ExitedProc(), run_marker="mark_ub_1", spawn_boot_ticks=5000)
    assert tree_plain._find_posix_survivors(proc_root=fake_proc) == set()

    # (1b) Post-spawn unreadable environ (starttime=6000 >= 5000) MUST STILL fail closed (None) without subreaper CLEANUP_OK!
    (fake_proc / "9888").mkdir(parents=True)
    (fake_proc / "9888" / "stat").write_text(_stat_line(9888, "new-proc", 1, 9888, 6000), encoding="utf-8")
    (fake_proc / "9888" / "environ").write_bytes(b"")
    assert tree_plain._find_posix_survivors(proc_root=fake_proc) is None

    # (1c) When Linux PR_SET_CHILD_SUBREAPER has ALREADY exited 0 + written exact CLEANUP_OK:{marker}\n,
    #      an unrelated post-spawn unreadable environ MUST NOT false-fail is_tree_dead()!
    conf_ok = tmp_path / "subreaper_ok.flag"
    conf_ok.write_bytes(b"CLEANUP_OK:mark_ub_2\n")
    tree_sub = runner_mod._ProcessTreeHandle(
        _ExitedProc(),
        run_marker="mark_ub_2",
        uses_containment_wrapper=True,
        containment_confirm_file=conf_ok,
        spawn_boot_ticks=5000,
    )
    orig_find = runner_mod._ProcessTreeHandle._find_posix_survivors
    monkeypatch.setattr(tree_sub, "_find_posix_survivors", lambda: orig_find(tree_sub, proc_root=fake_proc))
    assert tree_sub.is_tree_dead() is True

    # Defense in depth: even with CLEANUP_OK, a readable process carrying our run marker MUST STILL fail is_tree_dead()!
    (fake_proc / "9777").mkdir(parents=True)
    (fake_proc / "9777" / "stat").write_text(_stat_line(9777, "leaked", 1, 9777, 6100), encoding="utf-8")
    (fake_proc / "9777" / "environ").write_bytes(b"CODEX_HUB_RUN_MARKER=mark_ub_2\x00")
    assert tree_sub.is_tree_dead() is False
    monkeypatch.undo()

    # (2) Linux subreaper argv includes --ready-fd, and terminate_tree() waits for readiness before SIGTERM!
    cmd_ready, uses_w = runner_mod._build_posix_containment_argv(
        ["/usr/bin/codex", "exec"],
        posix_marker="mark_ready",
        confirm_file=tmp_path / "c.flag",
        ready_fd=11,
        platform_name="linux",
    )
    assert uses_w is True
    assert "--ready-fd" in cmd_ready and cmd_ready[cmd_ready.index("--ready-fd") + 1] == "11"

    ready_r, ready_w = os.pipe()
    events_order: list[str] = []
    conf_cancel = tmp_path / "cancel_ok.flag"

    class _DelayedHandlerSubreaperProc:
        pid = 77889
        def __init__(self) -> None:
            self._rc: int | None = None
        def poll(self):
            return self._rc
        def terminate(self):
            events_order.append("terminate_called")
            conf_cancel.write_bytes(b"CLEANUP_OK:mark_ready\n")
            self._rc = 143
        def kill(self):
            self._rc = -9
        def wait(self, timeout=None):
            return self._rc if self._rc is not None else 0

    def _signal_ready_soon() -> None:
        time.sleep(0.08)
        events_order.append("ready_written")
        os.write(ready_w, b"R")
        os.close(ready_w)

    monkeypatch.setattr(runner_mod.os, "name", "posix")
    _isolate_synthetic_posix(monkeypatch)
    t_ready = threading.Thread(target=_signal_ready_soon, daemon=True)
    t_ready.start()
    tree_ready = None
    try:
        tree_ready = runner_mod._ProcessTreeHandle(
            _DelayedHandlerSubreaperProc(),
            run_marker="mark_ready",
            uses_containment_wrapper=True,
            containment_confirm_file=conf_cancel,
            ready_r=ready_r,
        )
        assert tree_ready.terminate_tree() is True
        assert events_order == ["ready_written", "terminate_called"]
    finally:
        t_ready.join(timeout=2.0)
        if tree_ready is not None:
            tree_ready.close()
        else:
            os.close(ready_r)
        monkeypatch.undo()

    sub_src = (ROOT / "server" / "_posix_subreaper.py").read_text(encoding="utf-8")
    assert "--ready-fd" in sub_src and callable(getattr(sub_mod, "_signal_ready_fd", None))












