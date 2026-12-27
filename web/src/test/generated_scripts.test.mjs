// @vitest-environment node
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import zlib from "node:zlib";
import { spawn, spawnSync } from "node:child_process";
import { describe, expect, it } from "vitest";
import { THREE_PARTY_NODES } from "../data/workflowData";
import {
  DEFAULT_GENERATOR_CONFIG,
  generateBashScript,
  generatePowerShellScript,
  prepareDownloadContent,
} from "../utils/scriptGenerator";

describe("three-party gate examples", () => {
  const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
  const publish = THREE_PARTY_NODES.find((node) => node.id === "T08").snippet;

  it("accepts T13 as a final gate report with visual evidence", () => {
    const snippet = THREE_PARTY_NODES.find((node) => node.id === "T13").snippet;
    const result = spawnSync(python, ["-B", "-c", [
      "import json, sys",
      "from server.runner import parse_gate_report",
      "report = parse_gate_report(sys.stdin.read(), mode='final_gate', expected_screenshots=['shot.png'])",
      "print(json.dumps(report))",
    ].join("\n")], { cwd: path.resolve(".."), input: snippet, encoding: "utf8", timeout: 10_000 });
    expect(result.status, result.stderr).toBe(0);
    expect(JSON.parse(result.stdout)).toMatchObject({ verdict: "PASS", p0_count: 0, p1_count: 0 });
  });

  async function checkRealEndToEndPublish(shell, args, script, isPosix) {
    const repoRoot = path.resolve("..");
    const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), "hub_publish_e2e_"));
    const cwd = path.join(tmpRoot, "repo");
    const bareOrigin = path.join(tmpRoot, "origin.git");
    const auxDir = path.join(tmpRoot, "aux");
    try {
      fs.mkdirSync(cwd, { recursive: true });
      fs.mkdirSync(bareOrigin, { recursive: true });
      fs.mkdirSync(auxDir, { recursive: true });

      const gitDirWin = "C:\\Program Files\\Git\\cmd";
      const basePath = process.env.PATH ?? "";
      const envPath = process.platform === "win32" && fs.existsSync(gitDirWin) && !basePath.toLowerCase().includes(gitDirWin.toLowerCase())
        ? `${gitDirWin}${path.delimiter}${basePath}`
        : basePath;
      let resolvedPython = python;
      if (!path.isAbsolute(resolvedPython)) {
        const pyProbe = spawnSync(resolvedPython, ["-c", "import sys; print(sys.executable)"], {
          encoding: "utf8",
          timeout: 10_000,
          env: { ...process.env, PATH: envPath },
        });
        if (pyProbe.status === 0 && pyProbe.stdout.trim()) {
          resolvedPython = pyProbe.stdout.trim();
        }
      }
      let gitBin = process.platform === "win32" && fs.existsSync(path.join(gitDirWin, "git.exe"))
        ? path.join(gitDirWin, "git.exe")
        : "git";
      if (!path.isAbsolute(gitBin)) {
        const gitProbe = spawnSync(resolvedPython, ["-c", "import shutil; print(shutil.which('git') or '')"], {
          encoding: "utf8",
          timeout: 10_000,
          env: { ...process.env, PATH: envPath },
        });
        if (gitProbe.status === 0 && gitProbe.stdout.trim()) {
          gitBin = gitProbe.stdout.trim();
        }
      }
      // Prevent git_shim.py from recursively invoking itself on Linux/macOS when gitFailShimDir is prepended to PATH!
      expect(path.isAbsolute(gitBin), `Expected absolute git executable path, got '${gitBin}'`).toBe(true);
      const gitRun = (gitArgs, workDir = cwd) => {
        const res = spawnSync(gitBin, gitArgs, {
          cwd: workDir,
          encoding: "utf8",
          timeout: 15_000,
          env: { ...process.env, PATH: envPath },
        });
        expect(res.status, `git ${gitArgs.join(" ")} failed: ${res.stderr}`).toBe(0);
        return res.stdout.trim();
      };

      // Initialize REAL bare origin remote + REAL working repository on branch main!
      gitRun(["init", "--bare", bareOrigin], tmpRoot);
      gitRun(["init", "-b", "main"], cwd);
      gitRun(["config", "user.email", "test@example.com"], cwd);
      gitRun(["config", "user.name", "Hub Tester"], cwd);
      gitRun(["remote", "add", "origin", bareOrigin], cwd);

      // Copy REAL scripts + server package + workflow/mjs release assets into the temp repo!
      fs.writeFileSync(path.join(cwd, ".gitignore"), "__pycache__/\n*.pyc\n", "utf8");
      fs.cpSync(path.join(repoRoot, "scripts"), path.join(cwd, "scripts"), { recursive: true });
      fs.cpSync(path.join(repoRoot, "server"), path.join(cwd, "server"), {
        recursive: true,
        filter: (src) => !src.includes("__pycache__") && !src.includes(`${path.sep}tests`),
      });
      fs.mkdirSync(path.join(cwd, ".github", "workflows"), { recursive: true });
      fs.writeFileSync(path.join(cwd, ".github", "workflows", "deploy-pages.yml"), "name: Deploy Pages\n", "utf8");
      fs.mkdirSync(path.join(cwd, "web", "src", "test"), { recursive: true });
      fs.writeFileSync(path.join(cwd, "web", "src", "test", "sample.test.mjs"), "export const ok = true;\n", "utf8");
      fs.mkdirSync(path.join(cwd, "docs", "images"), { recursive: true });
      const validPng = buildMinimalValidPng();
      const shotNames = ["workflow-atlas.png", "three-party-workflow.png", "mobile-atlas.png"];
      const resetValidShots = () => {
        for (const s of shotNames) fs.writeFileSync(path.join(cwd, "docs", "images", s), validPng);
      };
      resetValidShots();

      gitRun(["add", "."], cwd);
      gitRun(["commit", "-m", "initial clean main"], cwd);
      const initialMainSha = gitRun(["rev-parse", "HEAD"], cwd);
      gitRun(["push", "-u", "origin", "main"], cwd);

      // Create a second commit on main that has NOT been pushed to origin yet (candidate release commit!)
      fs.writeFileSync(path.join(cwd, "web", "src", "test", "sample.test.mjs"), "export const ok = 2;\n", "utf8");
      gitRun(["add", "web/src/test/sample.test.mjs"], cwd);
      gitRun(["commit", "-m", "candidate release commit"], cwd);
      const candidateSha = gitRun(["rev-parse", "HEAD"], cwd);
      expect(candidateSha).not.toBe(initialMainSha);

      const mockCodexPy = path.join(auxDir, "mock_codex.py");
      const dispatchedShotsFile = path.join(auxDir, "dispatched_shots.json");
      const bundledFilesFile = path.join(auxDir, "bundled_files.json");
      fs.writeFileSync(mockCodexPy, [
        "import json, os, re, sys",
        "from pathlib import Path",
        "stdin_txt = sys.stdin.read()",
        "files = re.findall(r'^===== FILE: (.+?) =====$', stdin_txt, flags=re.M)",
        `Path(${JSON.stringify(bundledFilesFile)}).write_text(json.dumps(files), encoding='utf-8')`,
        "imgs = [sys.argv[i + 1] for i in range(len(sys.argv) - 1) if sys.argv[i] == '-i']",
        `Path(${JSON.stringify(dispatchedShotsFile)}).write_text(json.dumps(imgs), encoding='utf-8')`,
        "out = Path(sys.argv[sys.argv.index('-o') + 1])",
        "mode = os.environ.get('MOCK_VERDICT', 'PASS')",
        "if mode == 'PASS':",
        "    out.write_text('VISUAL_GATE: PASS\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')",
        "elif mode == 'NO_VIS':",
        "    out.write_text('P0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')",
        "else:",
        "    out.write_text('VISUAL_GATE: PASS\\nP0_COUNT: 0\\nP1_COUNT: 1\\nGATE_VERDICT: FAIL\\n', encoding='utf-8')",
      ].join("\n"), "utf8");

      let mockCodexBin;
      if (isPosix) {
        mockCodexBin = path.join(auxDir, "mock_codex.sh");
        fs.writeFileSync(mockCodexBin, `#!/usr/bin/env bash\nexec "${resolvedPython.replace(/\\/g, "/")}" "${mockCodexPy.replace(/\\/g, "/")}" "$@"\n`, "utf8");
        fs.chmodSync(mockCodexBin, 0o755);
      } else {
        mockCodexBin = path.join(auxDir, "mock_codex.cmd");
        fs.writeFileSync(mockCodexBin, `@echo off\r\n"${resolvedPython}" "${mockCodexPy}" %*\r\n`, "utf8");
      }

      const ghCallsFile = path.join(auxDir, "gh_calls.txt");
      const originMainSha = () => gitRun(["rev-parse", "refs/heads/main"], bareOrigin);
      const gitShimPy = path.join(auxDir, "git_shim.py");
      const runCase = (verdictMode, extraEnv = {}) => new Promise((resolve) => {
        fs.writeFileSync(ghCallsFile, "", "utf8");
        if (fs.existsSync(dispatchedShotsFile)) fs.unlinkSync(dispatchedShotsFile);
        if (fs.existsSync(bundledFilesFile)) fs.unlinkSync(bundledFilesFile);
        const expandedScript = script
          .replace(/__GH_CALLS__/g, isPosix ? ghCallsFile.replace(/\\/g, "/") : ghCallsFile)
          .replace(/__GIT_SHIM_PY__/g, isPosix ? gitShimPy.replace(/\\/g, "/") : gitShimPy);
        const child = spawn(shell, [...args, expandedScript], {
          cwd,
          env: {
            ...process.env,
            PATH: envPath,
            PYTHON: resolvedPython,
            CODEX_BIN: mockCodexBin,
            MOCK_VERDICT: verdictMode,
            ...extraEnv,
          },
        });
        let stdout = "";
        let stderr = "";
        child.stdout?.on("data", (d) => { stdout += d.toString("utf8"); });
        child.stderr?.on("data", (d) => { stderr += d.toString("utf8"); });
        const timer = setTimeout(() => { try { child.kill(); } catch {} }, 30_000);
        child.on("close", (code) => {
          clearTimeout(timer);
          resolve({ status: code, stdout, stderr });
        });
      });

      // 1a. Branch mismatch: clean feature branch checkout MUST NOT publish local main!
      gitRun(["checkout", "-b", "feature/unreviewed"], cwd);
      fs.writeFileSync(path.join(cwd, "web", "src", "test", "sample.test.mjs"), "export const ok = 3;\n", "utf8");
      gitRun(["add", "web/src/test/sample.test.mjs"], cwd);
      gitRun(["commit", "-m", "feature branch commit"], cwd);
      const rBranch = await runCase("PASS");
      expect(rBranch.status, "Branch mismatch MUST abort before publishing").not.toBe(0);
      expect(originMainSha()).toBe(initialMainSha);
      expect(fs.existsSync(dispatchedShotsFile)).toBe(false);
      gitRun(["checkout", "main"], cwd);

      // 1b. R15-P1-01: Case-mismatched branch 'Main' MUST be rejected case-sensitively!
      gitRun(["symbolic-ref", "HEAD", "refs/heads/Main"], cwd);
      const rCaseBranch = await runCase("PASS");
      expect(rCaseBranch.status, "Case-mismatched branch 'Main' MUST abort before publishing").not.toBe(0);
      expect(originMainSha()).toBe(initialMainSha);
      expect(fs.existsSync(dispatchedShotsFile)).toBe(false);
      gitRun(["symbolic-ref", "HEAD", "refs/heads/main"], cwd);

      // 1c. R15-P1-02: Failing `git status` with nonzero exit + empty stdout (before AND after review) MUST abort!
      const gitFailShimDir = path.join(auxDir, isPosix ? "git_fail_posix" : "git_fail_win");
      fs.mkdirSync(gitFailShimDir, { recursive: true });
      const statusCountFile = path.join(auxDir, "git_status_count.txt");
      fs.writeFileSync(gitShimPy, [
        "import os, subprocess, sys",
        "from pathlib import Path",
        `real_git = ${JSON.stringify(gitBin)}`,
        `cnt_file = Path(${JSON.stringify(statusCountFile)})`,
        "fail_at = int(os.environ.get('FAIL_GIT_STATUS_AT', '0'))",
        "if len(sys.argv) > 1 and sys.argv[1] == 'status':",
        "    n = int(cnt_file.read_text(encoding='utf-8').strip()) + 1 if cnt_file.exists() else 1",
        "    cnt_file.write_text(str(n), encoding='utf-8')",
        "    if fail_at == n:",
        "        raise SystemExit(128)",
        "raise SystemExit(subprocess.call([real_git, *sys.argv[1:]]))",
      ].join("\n"), "utf8");
      if (isPosix) {
        const gShim = path.join(gitFailShimDir, "git");
        fs.writeFileSync(gShim, `#!/usr/bin/env bash\nexec "${resolvedPython.replace(/\\/g, "/")}" "${gitShimPy.replace(/\\/g, "/")}" "$@"\n`, "utf8");
        fs.chmodSync(gShim, 0o755);
      } else {
        fs.writeFileSync(path.join(gitFailShimDir, "git.cmd"), `@echo off\r\n"${resolvedPython}" "${gitShimPy}" %*\r\n`, "utf8");
      }
      const shimPathEnv = `${gitFailShimDir}${path.delimiter}${envPath}`;
      for (const failAt of ["1", "2"]) {
        if (fs.existsSync(statusCountFile)) fs.unlinkSync(statusCountFile);
        const rStatFail = await runCase("PASS", { PATH: shimPathEnv, FAIL_GIT_STATUS_AT: failAt });
        expect(rStatFail.status, `git status failure #${failAt} with empty stdout MUST abort`).not.toBe(0);
        expect(originMainSha()).toBe(initialMainSha);
      }

      // 1d. R15-P1-03: Clean sparse-checkout omitting tracked .mjs file MUST abort before push!
      gitRun(["sparse-checkout", "init", "--cone"], cwd);
      gitRun(["sparse-checkout", "set", "scripts", "server", "docs", ".github"], cwd);
      expect(fs.existsSync(path.join(cwd, "web", "src", "test", "sample.test.mjs"))).toBe(false);
      expect(gitRun(["status", "--porcelain"], cwd)).toBe("");
      const rSparse = await runCase("PASS");
      expect(rSparse.status, "Sparse-checkout omission MUST abort before publishing").not.toBe(0);
      expect(originMainSha()).toBe(initialMainSha);
      gitRun(["sparse-checkout", "disable"], cwd);
      expect(fs.existsSync(path.join(cwd, "web", "src", "test", "sample.test.mjs"))).toBe(true);

      // 1e. R15-P1-04: Two unpublished commits (commit 1 adds secret, commit 2 removes it) MUST block push!
      const histLeakFile = path.join(cwd, "hist_leak_tmp.txt");
      fs.writeFileSync(histLeakFile, `KEY='${"AIza" + "P".repeat(30)}'\n`, "utf8");
      gitRun(["add", "hist_leak_tmp.txt"], cwd);
      gitRun(["commit", "-m", "commit 1 secret"], cwd);
      fs.unlinkSync(histLeakFile);
      gitRun(["add", "-A"], cwd);
      gitRun(["commit", "-m", "commit 2 remove secret"], cwd);
      const rTwoCommitLeak = await runCase("PASS");
      expect(rTwoCommitLeak.status, "Secret in earlier outgoing commit MUST block push").toBe(1);
      expect(originMainSha()).toBe(initialMainSha);
      gitRun(["reset", "--hard", candidateSha], cwd);

      // 2. Uncommitted working-tree changes on main MUST abort before Codex & push!
      const dirtyFile = path.join(cwd, "uncommitted_tmp.txt");
      fs.writeFileSync(dirtyFile, "dirty\n", "utf8");
      const rDirty = await runCase("PASS");
      expect(rDirty.status, "Dirty working tree MUST abort before publishing").not.toBe(0);
      expect(originMainSha()).toBe(initialMainSha);
      expect(fs.existsSync(dispatchedShotsFile)).toBe(false);
      fs.unlinkSync(dirtyFile);

      // 3. Missing required screenshot (committed on main) -> blocks BEFORE Codex & push!
      fs.unlinkSync(path.join(cwd, "docs", "images", "mobile-atlas.png"));
      gitRun(["add", "-A"], cwd);
      gitRun(["commit", "-m", "drop screenshot"], cwd);
      const rMiss = await runCase("PASS");
      expect(rMiss.status, rMiss.stderr).not.toBe(0);
      expect(originMainSha()).toBe(initialMainSha);
      expect(fs.existsSync(dispatchedShotsFile)).toBe(false);
      gitRun(["reset", "--hard", candidateSha], cwd);

      // 4. Corrupt/substituted screenshot (committed on main) -> blocks BEFORE Codex & push!
      fs.writeFileSync(path.join(cwd, "docs", "images", "mobile-atlas.png"), "NOT_A_PNG");
      gitRun(["add", "docs/images/mobile-atlas.png"], cwd);
      gitRun(["commit", "-m", "corrupt screenshot"], cwd);
      const rBadShot = await runCase("PASS");
      expect(rBadShot.status, rBadShot.stderr).not.toBe(0);
      expect(originMainSha()).toBe(initialMainSha);
      expect(fs.existsSync(dispatchedShotsFile)).toBe(false);
      gitRun(["reset", "--hard", candidateSha], cwd);

      // 5. Report missing VISUAL_GATE: PASS -> blocks push!
      const rNoVis = await runCase("NO_VIS");
      expect(rNoVis.status, rNoVis.stderr).not.toBe(0);
      expect(originMainSha()).toBe(initialMainSha);

      // 6. Secret committed on main -> real secret_scan.py (exit 1) blocks push!
      const leakFile = path.join(cwd, "leak_tmp.txt");
      fs.writeFileSync(leakFile, `TOKEN = '${"AIza" + "S".repeat(30)}'\n`, "utf8");
      gitRun(["add", "leak_tmp.txt"], cwd);
      gitRun(["commit", "-m", "committed secret"], cwd);
      const rLeak = await runCase("PASS");
      expect(rLeak.status, rLeak.stderr).toBe(1);
      expect(originMainSha()).toBe(initialMainSha);
      gitRun(["reset", "--hard", candidateSha], cwd);

      // 7. Unreadable invalid UTF-8 committed on main -> real secret_scan.py (exit 2) blocks push!
      const badUtf8File = path.join(cwd, "bad_utf8_tmp.txt");
      fs.writeFileSync(badUtf8File, Buffer.from([0x80, 0x81, 0xff, 0xfe]));
      gitRun(["add", "bad_utf8_tmp.txt"], cwd);
      gitRun(["commit", "-m", "committed bad utf8"], cwd);
      const rIncomp = await runCase("PASS");
      expect(rIncomp.status, rIncomp.stderr).toBe(2);
      expect(originMainSha()).toBe(initialMainSha);
      gitRun(["reset", "--hard", candidateSha], cwd);

      // 8. Clean main candidate commit passing all gates -> bundles workflows & .mjs tests,
      //    dispatches all 3 exact screenshots, pushes THAT EXACT SHA to bare origin/main, and watches CI!
      const rOk = await runCase("PASS");
      expect(rOk.status, `${rOk.stdout}\n${rOk.stderr}`).toBe(0);
      const dispatched = JSON.parse(fs.readFileSync(dispatchedShotsFile, "utf8")).map((p) => path.basename(p));
      expect(dispatched).toEqual(shotNames);
      const bundled = JSON.parse(fs.readFileSync(bundledFilesFile, "utf8"));
      expect(bundled).toContain(".github/workflows/deploy-pages.yml");
      expect(bundled).toContain("web/src/test/sample.test.mjs");
      expect(originMainSha()).toBe(candidateSha);
      expect(fs.readFileSync(ghCallsFile, "utf8").trim().split(/\r?\n/)).toEqual([
        "gh run watch --exit-status",
      ]);
    } finally {
      fs.rmSync(tmpRoot, { recursive: true, force: true });
    }
  }

  it.runIf(process.platform === "win32")("T08 pins clean main commit, covers workflows & .mjs, and blocks dirty/branch/gate/secret failures in Windows PowerShell 5.1", async () => {
    const block = publish.match(/^# Windows PowerShell 5\.1.*\n([\s\S]+?)\n# POSIX Bash/m)?.[1];
    expect(block).toBeTruthy();
    await checkRealEndToEndPublish("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command"], [
      "if ($PSVersionTable.PSVersion.ToString(2) -ne '5.1') { exit 99 }",
      "if ($env:PYTHON -ne 'python') { Set-Alias python $env:PYTHON }",
      "function gh { Add-Content -LiteralPath '__GH_CALLS__' -Value \"gh $args\" -Encoding Ascii }",
      block,
    ].join("\n"), false);
  }, 120_000);

  const bash = process.platform === "win32" ? "C:\\Program Files\\Git\\bin\\bash.exe" : "/bin/bash";
  it.runIf(fs.existsSync(bash))("T08 pins clean main commit, covers workflows & .mjs, and blocks dirty/branch/gate/secret failures in Bash", async () => {
    const block = publish.match(/^# POSIX Bash.*\n([\s\S]+)/m)?.[1];
    expect(block).toBeTruthy();
    await checkRealEndToEndPublish(bash, ["--noprofile", "--norc", "-c"], [
      'python3() { command "$PYTHON" "$@"; }',
      'git() { if [[ "${FAIL_GIT_STATUS_AT:-0}" != "0" ]]; then command "$PYTHON" "__GIT_SHIM_PY__" "$@"; else command git "$@"; fi; }',
      'gh() { echo "gh $*" >> "__GH_CALLS__"; }',
      block,
    ].join("\n"), true);
  }, 120_000);
});

function buildMinimalValidPng() {
  const crcTable = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
    crcTable[i] = c >>> 0;
  }
  const crc32 = (buf) => {
    let c = 0xffffffff;
    for (let i = 0; i < buf.length; i++) c = crcTable[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  };
  const makeChunk = (tag, data) => {
    const len = Buffer.alloc(4);
    len.writeUInt32BE(data.length, 0);
    const typeBuf = Buffer.from(tag, "ascii");
    const crcBuf = Buffer.alloc(4);
    crcBuf.writeUInt32BE(crc32(Buffer.concat([typeBuf, data])), 0);
    return Buffer.concat([len, typeBuf, data, crcBuf]);
  };
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(2, 0);
  ihdr.writeUInt32BE(2, 4);
  ihdr[8] = 8;
  ihdr[9] = 2;
  const rawPixels = Buffer.from([0, 10, 20, 30, 40, 50, 60, 0, 10, 20, 30, 40, 50, 60]);
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    makeChunk("IHDR", ihdr),
    makeChunk("IDAT", zlib.deflateSync(rawPixels)),
    makeChunk("IEND", Buffer.alloc(0)),
  ]);
}

describe("generated script real-shell behavioral execution (R6-P1-05/09/10)", () => {
  it("enforces synchronous screenshot validation, UTF-8 attachment-error detection, and single PASS emission", () => {
    const repoRoot = path.resolve(process.cwd(), "..");
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "hub_gen_exec_"));
    try {
      const wsDir = path.join(tmpDir, "ws");
      const binDir = path.join(tmpDir, "bin");
      fs.mkdirSync(wsDir, { recursive: true });
      fs.mkdirSync(binDir, { recursive: true });
      fs.writeFileSync(path.join(wsDir, "app.py"), "x = 1\n", "utf8");
      fs.writeFileSync(path.join(wsDir, "good.png"), buildMinimalValidPng());
      fs.writeFileSync(path.join(wsDir, "bad.png"), Buffer.from("not-a-valid-png"));

      let pyBin = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
      if (!path.isAbsolute(pyBin)) {
        const probe = spawnSync(pyBin, ["-c", "import sys; print(sys.executable)"], { encoding: "utf8", timeout: 10_000 });
        if (probe.status === 0 && probe.stdout.trim()) {
          pyBin = probe.stdout.trim();
        }
      }
      const markerPath = path.join(tmpDir, "codex_called.txt");
      const mockCodexPy = path.join(tmpDir, "mock_codex.py");
      fs.writeFileSync(
        mockCodexPy,
        [
          "import os, sys",
          "from pathlib import Path",
          "sys.stdin.read()",
          `Path(${JSON.stringify(markerPath)}).write_text('CALLED', encoding='utf-8')`,
          "out = None",
          "for i, a in enumerate(sys.argv):",
          "    if a == '-o' and i + 1 < len(sys.argv): out = Path(sys.argv[i + 1])",
          "if os.environ.get('MOCK_ATTACH_ERR') == '1':",
          "    sys.stderr.write('ERROR: Failed to load image good.png\\n')",
          "    sys.stderr.flush()",
          "if out:",
          "    out.write_text('VISUAL_GATE: PASS\\nP0_COUNT: 0\\nP1_COUNT: 0\\nGATE_VERDICT: PASS\\n', encoding='utf-8')",
        ].join("\n"),
        "utf8",
      );

      // 1. Real Bash execution of generateBashScript(final_gate)
      const bashBin = process.platform === "win32" ? "C:\\Program Files\\Git\\bin\\bash.exe" : "/bin/bash";
      if (fs.existsSync(bashBin)) {
        const pyPosix = pyBin.replace(/\\/g, "/");
        const mockPosix = mockCodexPy.replace(/\\/g, "/");
        if (path.isAbsolute(pyBin) || (process.platform === "win32" && pyBin !== "python3")) {
          const pyShim = path.join(binDir, "python3");
          fs.writeFileSync(pyShim, `#!/usr/bin/env bash\nexec "${pyPosix}" "$@"\n`, "utf8");
          fs.chmodSync(pyShim, 0o755);
        }
        const cxShim = path.join(binDir, "codex");
        fs.writeFileSync(cxShim, `#!/usr/bin/env bash\nexec "${pyPosix}" "${mockPosix}" "$@"\n`, "utf8");
        fs.chmodSync(cxShim, 0o755);
        const shEnv = {
          ...process.env,
          PATH: `${binDir}${path.delimiter}${process.env.PATH ?? ""}`,
        };

        // R6-P1-05: Corrupt screenshot MUST abort BEFORE launching codex!
        const badCfg = {
          ...DEFAULT_GENERATOR_CONFIG,
          workspacePath: wsDir.replace(/\\/g, "/"),
          bundleGlobs: "app.py",
          screenshots: "bad.png",
        };
        const badShFile = path.join(tmpDir, "gen_bad.sh");
        fs.writeFileSync(badShFile, generateBashScript(badCfg, "final_gate"), "utf8");
        const resBad = spawnSync(bashBin, [badShFile.replace(/\\/g, "/")], {
          cwd: repoRoot,
          env: shEnv,
          encoding: "utf8",
          timeout: 20_000,
        });
        expect(resBad.status).toBeGreaterThan(0);
        expect(fs.existsSync(markerPath)).toBe(false);

        // Valid screenshot MUST pass and emit GATE_VERDICT: PASS once!
        const okCfg = { ...badCfg, screenshots: "good.png" };
        const okShFile = path.join(tmpDir, "gen_ok.sh");
        fs.writeFileSync(okShFile, generateBashScript(okCfg, "final_gate"), "utf8");
        const resOk = spawnSync(bashBin, [okShFile.replace(/\\/g, "/")], {
          cwd: repoRoot,
          env: shEnv,
          encoding: "utf8",
          timeout: 20_000,
        });
        expect(resOk.status).toBe(0);
        expect(fs.existsSync(markerPath)).toBe(true);
        expect((resOk.stdout.match(/GATE_VERDICT: PASS/g) ?? []).length).toBe(1);
      }

      // 2. Real Windows PowerShell 5.1 execution of generatePowerShellScript(final_gate)
      if (process.platform === "win32") {
        const cxCmd = path.join(binDir, "codex.cmd");
        fs.writeFileSync(cxCmd, `@echo off\r\n"${pyBin}" "${mockCodexPy}" %*\r\n`, "utf8");
        if (path.isAbsolute(pyBin)) {
          const pyCmd = path.join(binDir, "python.cmd");
          fs.writeFileSync(pyCmd, `@echo off\r\n"${pyBin}" %*\r\n`, "utf8");
        }
        const psCfg = {
          ...DEFAULT_GENERATOR_CONFIG,
          workspacePath: wsDir,
          bundleGlobs: "app.py",
          screenshots: "good.png",
        };
        const psFile = path.join(tmpDir, "gen_gate.ps1");
        fs.writeFileSync(psFile, prepareDownloadContent(generatePowerShellScript(psCfg, "final_gate"), "gen_gate.ps1"), "utf8");

        // R6-P1-09: Stderr attachment error + PASS report MUST exit non-zero!
        const resPsErr = spawnSync(
          "powershell",
          ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", psFile],
          {
            cwd: repoRoot,
            env: {
              ...process.env,
              CODEX_BIN: cxCmd,
              MOCK_ATTACH_ERR: "1",
              PATH: `${binDir}${path.delimiter}${process.env.PATH ?? ""}`,
            },
            encoding: "utf8",
            timeout: 25_000,
          },
        );
        expect(resPsErr.status).toBeGreaterThan(0);

        // Clean run without attachment error MUST exit 0 and emit PASS once!
        const resPsOk = spawnSync(
          "powershell",
          ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", psFile],
          {
            cwd: repoRoot,
            env: {
              ...process.env,
              CODEX_BIN: cxCmd,
              MOCK_ATTACH_ERR: "0",
              PATH: `${binDir}${path.delimiter}${process.env.PATH ?? ""}`,
            },
            encoding: "utf8",
            timeout: 25_000,
          },
        );
        expect(resPsOk.status).toBe(0);
        expect((resPsOk.stdout.match(/GATE_VERDICT: PASS/g) ?? []).length).toBe(1);

        // R8-P1-05: Non-ASCII Chinese workspace & screenshot path under native PS 5.1 WITHOUT PYTHONUTF8/PYTHONIOENCODING!
        const cnWsDir = path.join(tmpDir, "中文工作区");
        fs.mkdirSync(cnWsDir, { recursive: true });
        fs.writeFileSync(path.join(cnWsDir, "app.py"), "x = 1\n", "utf8");
        fs.writeFileSync(path.join(cnWsDir, "截图一.png"), buildMinimalValidPng());
        const cnPsCfg = {
          ...DEFAULT_GENERATOR_CONFIG,
          workspacePath: cnWsDir,
          bundleGlobs: "app.py",
          screenshots: "截图一.png",
        };
        const cnPsFile = path.join(tmpDir, "gen_gate_cn.ps1");
        fs.writeFileSync(cnPsFile, prepareDownloadContent(generatePowerShellScript(cnPsCfg, "final_gate"), "gen_gate_cn.ps1"), "utf8");
        const cleanEnv = { ...process.env };
        delete cleanEnv.PYTHONUTF8;
        delete cleanEnv.PYTHONIOENCODING;
        const resPsCn = spawnSync(
          "powershell",
          ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", cnPsFile],
          {
            cwd: repoRoot,
            env: {
              ...cleanEnv,
              CODEX_BIN: cxCmd,
              MOCK_ATTACH_ERR: "0",
              PATH: `${binDir}${path.delimiter}${process.env.PATH ?? ""}`,
            },
            encoding: "utf8",
            timeout: 25_000,
          },
        );
        expect(resPsCn.status).toBe(0);
        expect((resPsCn.stdout.match(/GATE_VERDICT: PASS/g) ?? []).length).toBe(1);

        // R10-P1-05 & R11-P1-05: Generated PowerShell script MUST work via ISOLATED PATH discovery
        // when npm-style codex.ps1 + codex.cmd shims (or codex.ps1 alone) precede a LATER decoy codex.cmd,
        // NEVER skipping prepended codex.ps1 to hit the decoy or an installed host codex!
        const ps1BinDir = path.join(tmpDir, "bin_ps1_shim");
        const decoyBinDir = path.join(tmpDir, "bin_decoy_later");
        const decoyMarker = path.join(tmpDir, "decoy_called.txt");
        const shimKindMarker = path.join(tmpDir, "shim_kind.txt");
        fs.mkdirSync(ps1BinDir, { recursive: true });
        fs.mkdirSync(decoyBinDir, { recursive: true });
        fs.writeFileSync(
          path.join(decoyBinDir, "codex.cmd"),
          `@echo off\r\necho DECOY > "${decoyMarker}"\r\nexit /b 99\r\n`,
          "utf8",
        );
        fs.writeFileSync(
          path.join(ps1BinDir, "codex.ps1"),
          `Set-Content -LiteralPath "${shimKindMarker}" -Value "PS1" -NoNewline\r\n& "${pyBin}" "${mockCodexPy}" @args\r\nexit $LASTEXITCODE\r\n`,
          "utf8",
        );
        fs.writeFileSync(
          path.join(ps1BinDir, "codex.cmd"),
          `@echo off\r\n>"${shimKindMarker}" echo CMD\r\n"${pyBin}" "${mockCodexPy}" %*\r\n`,
          "utf8",
        );
        if (path.isAbsolute(pyBin)) {
          fs.writeFileSync(path.join(ps1BinDir, "python.cmd"), `@echo off\r\n"${pyBin}" %*\r\n`, "utf8");
        }
        const winSys = process.env.SystemRoot || "C:\\Windows";
        const isolatedPath = [
          ps1BinDir,
          decoyBinDir,
          path.join(winSys, "System32"),
          path.join(winSys, "System32", "WindowsPowerShell", "v1.0"),
        ].join(path.delimiter);
        const pathOnlyEnv = { ...cleanEnv, MOCK_ATTACH_ERR: "0", PATH: isolatedPath };
        delete pathOnlyEnv.CODEX_BIN;

        // Case 1: Both codex.ps1 and codex.cmd in first PATH dir -> prefers sibling codex.cmd in THAT dir!
        if (fs.existsSync(markerPath)) fs.unlinkSync(markerPath);
        if (fs.existsSync(shimKindMarker)) fs.unlinkSync(shimKindMarker);
        if (fs.existsSync(decoyMarker)) fs.unlinkSync(decoyMarker);
        const resPsPathBoth = spawnSync(
          path.join(winSys, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"),
          ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", psFile],
          { cwd: repoRoot, env: pathOnlyEnv, encoding: "utf8", timeout: 25_000 },
        );
        expect(resPsPathBoth.status).toBe(0);
        expect(fs.existsSync(markerPath)).toBe(true);
        expect(fs.readFileSync(shimKindMarker, "utf8").trim()).toBe("CMD");
        expect(fs.existsSync(decoyMarker)).toBe(false);
        expect((resPsPathBoth.stdout.match(/GATE_VERDICT: PASS/g) ?? []).length).toBe(1);

        // Case 2: Remove codex.cmd so ONLY codex.ps1 exists in first PATH dir (with decoy codex.cmd later on PATH!)
        fs.unlinkSync(path.join(ps1BinDir, "codex.cmd"));
        if (fs.existsSync(markerPath)) fs.unlinkSync(markerPath);
        if (fs.existsSync(shimKindMarker)) fs.unlinkSync(shimKindMarker);
        if (fs.existsSync(decoyMarker)) fs.unlinkSync(decoyMarker);
        const resPsPathPs1Only = spawnSync(
          path.join(winSys, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"),
          ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", psFile],
          { cwd: repoRoot, env: pathOnlyEnv, encoding: "utf8", timeout: 25_000 },
        );
        expect(resPsPathPs1Only.status).toBe(0);
        expect(fs.existsSync(markerPath)).toBe(true);
        expect(fs.readFileSync(shimKindMarker, "utf8").trim()).toBe("PS1");
        expect(fs.existsSync(decoyMarker)).toBe(false);
        expect((resPsPathPs1Only.stdout.match(/GATE_VERDICT: PASS/g) ?? []).length).toBe(1);
      }
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  }, 60_000);
});
