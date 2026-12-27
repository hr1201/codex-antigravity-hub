import type { Locale } from "../data/workflowData";

export interface GeneratorConfig {
  projectName: string;
  workspacePath: string;
  trackAGlobs: string;
  trackBGlobs: string;
  model: string;
  devEffort: "medium" | "high";
  gateEffort: "high" | "xhigh";
  screenshots: string;
  bundleGlobs: string;
}

export const DEFAULT_GENERATOR_CONFIG: GeneratorConfig = {
  projectName: "my-fullstack-app",
  workspacePath: "E:\\Projects\\my-fullstack-app",
  trackAGlobs: "web/**, docker/**, .github/workflows/**, README*.md",
  trackBGlobs: "backend/**, server/**",
  model: "gpt-6.3-astra",
  devEffort: "high",
  gateEffort: "xhigh",
  screenshots: "docs/images/desktop.png, docs/images/mobile.png",
  bundleGlobs: "backend/**/*.py, server/**/*.py, scripts/**, web/src/**/*.ts, web/src/**/*.tsx, web/src/**/*.mjs, docker/**, .github/workflows/*.yml",
};

/** PowerShell 5.1 single-quoted string literal: $ and ` are literal; ASCII ' and Unicode curly single quotes are doubled. */
export function psSingleQuote(value: string): string {
  return "'" + value.replace(/['\u2018\u2019\u201A\u201B]/g, "$&$&") + "'";
}

/** Add UTF-8 BOM for downloaded .ps1 files so Windows PowerShell 5.1 preserves non-ASCII Unicode paths. */
export function prepareDownloadContent(content: string, filename: string): string {
  return filename.toLowerCase().endsWith(".ps1") ? "\uFEFF" + content : content;
}

/** POSIX sh / Bash single-quoted string literal: safe against spaces, $, backticks, quotes */
export function shSingleQuote(value: string): string {
  return "'" + value.replace(/'/g, "'\"'\"'") + "'";
}

function splitCsv(raw: string): string[] {
  return raw
    .split(/[\r\n,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

const R6_GATE_POLICY = "Under R6, count P0/P1 rejection rounds per track. Return findings to the owning author. For rounds 1 and 2, reproduce each defect with a failing test, fix it, rerun the full suite and request a fresh gate review. If Round 3 fails, trigger mandatory stop-loss and halt retries. The author and reviewer must each submit an independent recommendation to the Owner for binding arbitration.";

export function generateHubKickoff(cfg: GeneratorConfig, locale: Locale): string {
  if (locale === "en-US") {
    return [
      `Use the Six-Stage Codex × Antigravity Hub workflow to build "${cfg.projectName}" in ${cfg.workspacePath}:`,
      `1. Draft a versioned Design Spec + Contract Lock and dispatch a read-only Codex blind review (${cfg.model} · ${cfg.devEffort}, ≤2 rounds), then pause for my approval.`,
      `2. Once approved, enforce zero-overlap ownership: Track A (${cfg.trackAGlobs}) dispatched to local Codex (${cfg.model} · ${cfg.devEffort}), Track B (${cfg.trackBGlobs}) implemented in parallel by Hub.`,
      `3. After both tracks pass typecheck/tests/build with exit 0, boot the real single-port app and capture live desktop + mobile Playwright screenshots (${cfg.screenshots}) asserting zero console/page/network errors.`,
      `4. Open a brand-new read-only Codex Final Gate thread (${cfg.model} · ${cfg.gateEffort}, --no-subagents) with the bundled source + screenshots (-i). Proceed only with P0_COUNT: 0, P1_COUNT: 0, and GATE_VERDICT: PASS.`,
      `   ${R6_GATE_POLICY}`,
      `5. Run a zero-leak secret scan across all tracked files before committing, publishing, and reporting back.`,
    ].join("\n");
  }

  return [
    `请使用「Codex × Antigravity 六阶段 Hub 协作方案」在 ${cfg.workspacePath} 构建「${cfg.projectName}」：`,
    `1. 先输出带版本号的设计方案与锁定契约（Contract Lock），并调用本地 Codex（${cfg.model} · ${cfg.devEffort}，-s read-only）做 ≤2 轮独立盲评，补齐边界漏洞后发我拍板确认；`,
    `2. 拍板后划定零重叠目录所有权：Track A（${cfg.trackAGlobs}）派发给本地 Codex（${cfg.model} · ${cfg.devEffort}），Track B（${cfg.trackBGlobs}）由你并行实施；`,
    `3. 双线均跑通各自 typecheck / 单测 / 构建（退出码 0）后，启动真实单端口服务做桌面端与移动端 Playwright 实渲验收并保存截图（${cfg.screenshots}），确保零控制台与网络报错；`,
    `4. 新开完全独立的 Codex 终审线程（${cfg.model} · ${cfg.gateEffort}，-s read-only --no-subagents），通过 stdin 打包全量核心源码并附带 -i 实渲图。仅在 P0_COUNT: 0、P1_COUNT: 0、GATE_VERDICT: PASS 时放行。`,
    "   按 R6 将 P0/P1 问题打回原编写者，打回轮次按线独立计数。前两轮先写失败测试复现问题，再修复、跑全量回归并新开线程复审。第 3 轮仍未通过时强制止损，停止重试。编写方与审查方各自提交一份独立推荐方案，交负责人作出具有约束力的最终裁决。",
    `5. 终审通过后执行全仓敏感信息零泄漏扫描，再统一提交/发布并用中文汇报实测结果。`,
  ].join("\n");
}

function trimTrailingSlashes(raw: string): string {
  const s = raw.trim();
  if (s.length <= 3 && /^[A-Za-z]:[\\/]?$/.test(s)) return s;
  if (s === "/") return s;
  return s.replace(/[\\/]+$/, "");
}

function psCodexLookupLines(): string[] {
  return [
    "[Console]::InputEncoding = $OutputEncoding = [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)",
    "$cx = if ($env:CODEX_BIN -and (Test-Path -LiteralPath $env:CODEX_BIN)) { (Resolve-Path -LiteralPath $env:CODEX_BIN).Path } else { $null }",
    "if (-not $cx) {",
    "  $cmds = @(Get-Command codex -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -and (Test-Path -LiteralPath $_.Source) })",
    "  if ($cmds.Count -gt 0) {",
    "    $firstDir = Split-Path -Parent $cmds[0].Source",
    "    $sameDirApp = $cmds | Where-Object { (Split-Path -Parent $_.Source) -eq $firstDir -and $_.CommandType -eq 'Application' -and $_.Source -match '\\.(exe|cmd|bat|com)$' } | Select-Object -First 1",
    "    if ($sameDirApp) { $cx = $sameDirApp.Source }",
    "    else {",
    "      $cand = $cmds[0].Source",
    "      if ($cand -match '\\.ps1$') {",
    "        $sibExe = [System.IO.Path]::ChangeExtension($cand, '.exe')",
    "        $sibCmd = [System.IO.Path]::ChangeExtension($cand, '.cmd')",
    "        if (Test-Path -LiteralPath $sibExe) { $cx = $sibExe } elseif (Test-Path -LiteralPath $sibCmd) { $cx = $sibCmd } else { $cx = $cand }",
    "      } else { $cx = $cand }",
    "    }",
    "  }",
    "}",
    "if (-not $cx) { $alias = Join-Path $env:LOCALAPPDATA 'Microsoft\\WindowsApps\\codex.exe'; if (Test-Path -LiteralPath $alias) { $cx = $alias } }",
    "if (-not $cx) {",
    "  $pkgLoc = (Get-AppxPackage -Name 'OpenAI.Codex' -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty InstallLocation)",
    "  if ($pkgLoc) { $cand = Join-Path $pkgLoc 'app\\resources\\codex.exe'; if (Test-Path -LiteralPath $cand) { $cx = $cand } }",
    "}",
    "if (-not $cx) { $cx = (Get-ChildItem 'C:\\Program Files\\WindowsApps\\OpenAI.Codex_*\\app\\resources\\codex.exe' -ErrorAction SilentlyContinue | Select-Object -Last 1).FullName }",
    "if (-not $cx) { throw 'codex CLI not found in CODEX_BIN, PATH, or WindowsApps.' }",
  ];
}

export function generatePowerShellScript(cfg: GeneratorConfig, mode: "track_dev" | "final_gate"): string {
  const wsLit = psSingleQuote(trimTrailingSlashes(cfg.workspacePath));
  const modelLit = psSingleQuote(cfg.model);
  const images = splitCsv(cfg.screenshots);
  const globs = splitCsv(cfg.bundleGlobs);
  const safeProj = cfg.projectName.replace(/[^A-Za-z0-9_-]/g, "_") || "project";

  if (mode === "track_dev") {
    return [
      "# Windows PowerShell 5.1 — Track A Codex Parallel Dev Dispatch",
      ...psCodexLookupLines(),
      `$ws = ${wsLit}`,
      "$runId = [guid]::NewGuid().ToString('N')",
      "$runTmpDir = Join-Path $env:TEMP ('codex_hub_' + $runId)",
      "New-Item -ItemType Directory -Path $runTmpDir -Force | Out-Null",
      "$tmp = Join-Path $runTmpDir 'prompt.txt'",
      "$runLog = Join-Path $runTmpDir 'codex.log'",
      "$privateReport = Join-Path $runTmpDir 'report.md'",
      `$outReport = Join-Path $env:TEMP ('${safeProj}_track_a_' + $runId.Substring(0, 8) + '_report.md')`,
      "",
      "$prompt = @'",
      `You are Track A (Codex Dev · ${cfg.model} · ${cfg.devEffort}) for ${cfg.projectName.replace(/\r?\n/g, " ")}.`,
      "## Strict Exclusive File Ownership",
      `ONLY edit inside: ${cfg.trackAGlobs.replace(/\r?\n/g, " ")}`,
      `Do NOT touch: ${cfg.trackBGlobs.replace(/\r?\n/g, " ")}`,
      "",
      "## Verification Before Finish",
      "Run typecheck, unit tests, and production build; confirm ALL exit 0.",
      "'@",
      "",
      "try {",
      "  [System.IO.File]::WriteAllText($tmp, $prompt, (New-Object System.Text.UTF8Encoding($false)))",
      `  $devArgs = @('exec', '--skip-git-repo-check', '-C', $ws, '-m', ${modelLit}, '--effort', ${psSingleQuote(cfg.devEffort)}, '--approve-for-me', '-o', $privateReport, '-')`,
      "  python scripts/verify_gate.py --exec-capture --stdin-file $tmp --log-file $runLog -- $cx @devArgs",
      "  $ec = $LASTEXITCODE",
      "  if ($ec -eq 0 -and (Test-Path -LiteralPath $privateReport)) {",
      "    Copy-Item -LiteralPath $privateReport -Destination $outReport -Force",
      "    Get-Content -LiteralPath $privateReport -Raw -Encoding UTF8",
      "  } elseif (Test-Path -LiteralPath $runLog) {",
      "    $errPreview = [System.IO.File]::ReadAllText($runLog, (New-Object System.Text.UTF8Encoding($false, $false)))",
      "    if ($errPreview) { [Console]::Error.WriteLine($errPreview) }",
      "  }",
      "  exit $ec",
      "} finally {",
      "  Remove-Item -LiteralPath $runTmpDir -Recurse -Force -ErrorAction SilentlyContinue",
      "}",
    ].join("\n");
  }

  const imgArray = images.map((img) => `  ${psSingleQuote(img)}`).join(",\n");
  const globArgs = globs.map((g) => psSingleQuote(g)).join(", ");

  return [
    "# Windows PowerShell 5.1 — Fresh-Thread Codex Final Code & Visual Gate",
    ...psCodexLookupLines(),
    `$ws = (Resolve-Path -LiteralPath ${wsLit}).Path`,
    "if ($ws.Length -gt 3) { $ws = $ws.TrimEnd('\\', '/') }",
    "$runId = [guid]::NewGuid().ToString('N')",
    "$runTmpDir = Join-Path $env:TEMP ('codex_hub_' + $runId)",
    "New-Item -ItemType Directory -Path $runTmpDir -Force | Out-Null",
    "$pkg = Join-Path $runTmpDir 'bundle.txt'",
    "$hdrFile = Join-Path $runTmpDir 'header.txt'",
    "$valOutFile = Join-Path $runTmpDir 'validated_shots.txt'",
    "$runLog = Join-Path $runTmpDir 'codex.log'",
    "$privateReport = Join-Path $runTmpDir 'report.md'",
    "$utf8NoBom = New-Object System.Text.UTF8Encoding($false)",
    `$outReport = Join-Path $env:TEMP ('${safeProj}_gate_' + $runId.Substring(0, 8) + '_report.md')`,
    "",
    "# 1. Bundle source files via stdin to avoid Windows read-only nested-shell errors",
    `$globs = @(${globArgs})`,
    "$header = @'",
    `You are the sole Final Code & Visual Gate (${cfg.model} · ${cfg.gateEffort}) for ${cfg.projectName.replace(/\r?\n/g, " ")}.`,
    "Inspect all bundled source files and attached screenshots (-i) for P0/P1 release blockers.",
    ...(images.length > 0 ? ["Confirm visual review explicitly with: VISUAL_GATE: PASS (or VISUAL_GATE: FAIL)."] : []),
    "End your report with exact contiguous machine-readable footer lines:",
    "P0_COUNT: <int>",
    "P1_COUNT: <int>",
    "GATE_VERDICT: PASS  (ONLY if 0 P0 and 0 P1) OR GATE_VERDICT: FAIL",
    "'@",
    "try {",
    "  [System.IO.File]::WriteAllText($hdrFile, $header, $utf8NoBom)",
    "  python scripts/bundle_gate.py --workspace $ws --out $pkg --include ($globs -join ',') --header-file $hdrFile",
    "  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }",
    "",
    "  # 2. Validate requested screenshots via UTF-8 result file (Windows ANSI-safe!) and invoke fresh read-only Codex thread",
    `  $argsList = @('exec', '--skip-git-repo-check', '-C', $ws, '-s', 'read-only', '--no-subagents', '-m', ${modelLit}, '--effort', ${psSingleQuote(cfg.gateEffort)})`,
    "  $verifyShotArgs = @()",
    ...(images.length > 0
      ? [
          "  $screenshots = @(",
          imgArray,
          "  )",
          "  $valArgs = @('scripts/verify_gate.py', '--validate-images', '--workspace', $ws, '--out-file', $valOutFile)",
          "  foreach ($img in $screenshots) {",
          "    $valArgs += @('--screenshot', $img)",
          "  }",
          "  python @valArgs",
          "  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }",
          "  if (-not (Test-Path -LiteralPath $valOutFile)) { [Console]::Error.WriteLine('ERROR: Screenshot list file missing.'); exit 2 }",
          "  $resolvedShots = @([System.IO.File]::ReadAllLines($valOutFile, $utf8NoBom) | Where-Object { $_ -and $_.Trim() })",
          "  if ($resolvedShots.Count -ne $screenshots.Count) { [Console]::Error.WriteLine('ERROR: Screenshot validation count mismatch.'); exit 2 }",
          "  foreach ($absImg in $resolvedShots) {",
          "    if (-not (Test-Path -LiteralPath $absImg)) { [Console]::Error.WriteLine('ERROR: Validated screenshot missing: ' + $absImg); exit 2 }",
          "    $argsList += @('-i', $absImg); $verifyShotArgs += @('--screenshot', $absImg)",
          "  }",
        ]
      : []),
    "  $argsList += @('-o', $privateReport, '-')",
    "  # R9-P1-06: Preserve raw unmodified OS bytes from stdout+stderr for strict verify_gate.py verification!",
    "  python scripts/verify_gate.py --exec-capture --stdin-file $pkg --log-file $runLog -- $cx @argsList",
    "  $ec = $LASTEXITCODE",
    "  if ($ec -ne 0) {",
    "    if (Test-Path -LiteralPath $runLog) {",
    "      $errPreview = [System.IO.File]::ReadAllText($runLog, (New-Object System.Text.UTF8Encoding($false, $false)))",
    "      if ($errPreview) { [Console]::Error.WriteLine($errPreview) }",
    "    }",
    "    exit $ec",
    "  }",
    "  python scripts/verify_gate.py --report $privateReport --log-file $runLog --stdin-file $pkg --mode final_gate --print-report @verifyShotArgs",
    "  $verifyExit = $LASTEXITCODE",
    "  if (Test-Path -LiteralPath $privateReport) { Copy-Item -LiteralPath $privateReport -Destination $outReport -Force }",
    "  exit $verifyExit",
    "} finally {",
    "  Remove-Item -LiteralPath $runTmpDir -Recurse -Force -ErrorAction SilentlyContinue",
    "}",
  ].join("\n");
}

export function generateBashScript(cfg: GeneratorConfig, mode: "track_dev" | "final_gate"): string {
  const wsLit = shSingleQuote(trimTrailingSlashes(cfg.workspacePath));
  const modelLit = shSingleQuote(cfg.model);
  const images = splitCsv(cfg.screenshots);
  const globs = splitCsv(cfg.bundleGlobs).join(",");
  const safeProj = cfg.projectName.replace(/[^A-Za-z0-9_-]/g, "_") || "project";

  if (mode === "track_dev") {
    return [
      "#!/usr/bin/env bash",
      "set -euo pipefail",
      `WS=${wsLit}`,
      'RUN_TMP="$(mktemp -d "${TMPDIR:-/tmp}/codex_hub.XXXXXX")"',
      'chmod 700 "$RUN_TMP"',
      'trap \'rm -rf "$RUN_TMP"\' EXIT',
      'RUN_LOG="$RUN_TMP/codex.log"',
      `REPORT_DIR="$(mktemp -d "\${TMPDIR:-/tmp}/${safeProj}_track_a.XXXXXX")"`,
      'chmod 700 "$REPORT_DIR"',
      'OUT="$REPORT_DIR/report.md"',
      `codex exec --skip-git-repo-check -C "$WS" -m ${modelLit} --effort ${shSingleQuote(cfg.devEffort)} --approve-for-me -o "$OUT" - > "$RUN_LOG" 2>&1 <<'HUB_PROMPT_EOF'`,
      `You are Track A (Codex Dev · ${cfg.model} · ${cfg.devEffort}) for ${cfg.projectName.replace(/\r?\n/g, " ")}.`,
      `ONLY edit inside: ${cfg.trackAGlobs.replace(/\r?\n/g, " ")}`,
      `Do NOT touch: ${cfg.trackBGlobs.replace(/\r?\n/g, " ")}`,
      "Run typecheck, unit tests, and production build; confirm ALL exit 0.",
      "HUB_PROMPT_EOF",
      'cat "$OUT"',
    ].join("\n");
  }

  const visReq = images.length > 0 ? "\nConfirm visual review explicitly with: VISUAL_GATE: PASS (or VISUAL_GATE: FAIL)." : "";
  const headerText = `Final Code & Visual Gate for ${cfg.projectName.replace(/\r?\n/g, " ")}.${visReq}\nEnd with exact contiguous lines:\nP0_COUNT: <int>\nP1_COUNT: <int>\nGATE_VERDICT: PASS|FAIL`;
  const execLines = images.length > 0
    ? [
        `SCREENSHOTS=(${images.map((img) => shSingleQuote(img)).join(" ")})`,
        "VAL_ARGS=(scripts/verify_gate.py --validate-images --workspace \"$WS\")",
        'for img in "${SCREENSHOTS[@]}"; do',
        '  VAL_ARGS+=(--screenshot "$img")',
        "done",
        'VAL_OUT="$RUN_TMP/validated_shots.txt"',
        'python3 "${VAL_ARGS[@]}" > "$VAL_OUT"',
        "IMG_ARGS=()",
        "VERIFY_SHOT_ARGS=()",
        "RESOLVED_COUNT=0",
        'while IFS= read -r abs_img || [[ -n "$abs_img" ]]; do',
        '  abs_img="${abs_img%$\'\\r\'}"',
        '  [[ -z "$abs_img" ]] && continue',
        '  IMG_ARGS+=(-i "$abs_img")',
        '  VERIFY_SHOT_ARGS+=(--screenshot "$abs_img")',
        '  RESOLVED_COUNT=$((RESOLVED_COUNT + 1))',
        'done < "$VAL_OUT"',
        'if [[ "$RESOLVED_COUNT" -ne "${#SCREENSHOTS[@]}" ]]; then',
        '  echo "ERROR: Validated screenshot count mismatch ($RESOLVED_COUNT vs ${#SCREENSHOTS[@]})." >&2',
        '  exit 2',
        'fi',
        `codex exec --skip-git-repo-check -C "$WS" -s read-only --no-subagents -m ${modelLit} --effort ${shSingleQuote(cfg.gateEffort)} "\${IMG_ARGS[@]}" -o "$PRIVATE_REPORT" - < "$PKG" > "$RUN_LOG" 2>&1 || { cat "$RUN_LOG" >&2; exit 1; }`,
        'VERIFY_RC=0',
        'python3 scripts/verify_gate.py --report "$PRIVATE_REPORT" --log-file "$RUN_LOG" --stdin-file "$PKG" --mode final_gate --print-report "${VERIFY_SHOT_ARGS[@]}" || VERIFY_RC=$?',
        'if [[ -f "$PRIVATE_REPORT" ]]; then cp "$PRIVATE_REPORT" "$OUT"; fi',
        'exit "$VERIFY_RC"',
      ]
    : [
        `codex exec --skip-git-repo-check -C "$WS" -s read-only --no-subagents -m ${modelLit} --effort ${shSingleQuote(cfg.gateEffort)} -o "$PRIVATE_REPORT" - < "$PKG" > "$RUN_LOG" 2>&1 || { cat "$RUN_LOG" >&2; exit 1; }`,
        'VERIFY_RC=0',
        'python3 scripts/verify_gate.py --report "$PRIVATE_REPORT" --log-file "$RUN_LOG" --stdin-file "$PKG" --mode final_gate --print-report || VERIFY_RC=$?',
        'if [[ -f "$PRIVATE_REPORT" ]]; then cp "$PRIVATE_REPORT" "$OUT"; fi',
        'exit "$VERIFY_RC"',
      ];

  return [
    "#!/usr/bin/env bash",
    "set -euo pipefail",
    `WS="$(cd ${wsLit} && pwd)"`,
    'RUN_TMP="$(mktemp -d "${TMPDIR:-/tmp}/codex_hub.XXXXXX")"',
    'chmod 700 "$RUN_TMP"',
    'trap \'rm -rf "$RUN_TMP"\' EXIT',
    'PKG="$RUN_TMP/bundle.txt"',
    'RUN_LOG="$RUN_TMP/codex.log"',
    'PRIVATE_REPORT="$RUN_TMP/report.md"',
    `REPORT_DIR="$(mktemp -d "\${TMPDIR:-/tmp}/${safeProj}_gate.XXXXXX")"`,
    'chmod 700 "$REPORT_DIR"',
    'OUT="$REPORT_DIR/report.md"',
    `python3 scripts/bundle_gate.py --workspace "$WS" --out "$PKG" --include ${shSingleQuote(globs)} --header ${shSingleQuote(headerText)}`,
    ...execLines,
  ].join("\n");
}

export function generateSkillMarkdown(cfg: GeneratorConfig): string {
  return [
    "---",
    "name: codex-antigravity-hub",
    "description: Orchestrate six-stage Codex x Antigravity multi-agent collaboration with locked contracts, zero-overlap ownership, live Playwright verification, fresh-thread xhigh Final Gate, and zero-leak publishing.",
    "---",
    "",
    "# Codex × Antigravity Hub Collaboration Skill",
    "",
    "Use this skill whenever coordinating Antigravity (Hub + Track B + Integrator) with local Codex CLI (Blind Review + Track A + Final Gate).",
    "",
    "## Workflow Stages",
    "1. **Spec & Blind Review**: Write a versioned Contract Lock, run <=2 read-only Codex blind-review rounds (`-s read-only -m " + cfg.model + " --effort " + cfg.devEffort + "`), and get owner sign-off.",
    `2. **Exclusive Ownership**: Partition globs with zero overlap (e.g., Track A: \`${cfg.trackAGlobs}\`, Track B: \`${cfg.trackBGlobs}\`).`,
    "3. **Parallel Build**: Dispatch Track A to Codex (`--effort " + cfg.devEffort + " --approve-for-me`) while executing Track B in parallel; both tracks must finish with fresh exit-0 tests and builds.",
    "4. **Live Render Check**: Start the real single-port server, run Playwright across desktop & mobile asserting zero console/page/network errors and zero horizontal overflow, and capture screenshots.",
    "5. **Fresh-Thread xhigh Final Gate**: Bundle source via stdin (`scripts/bundle_gate.py`) and launch a brand-new read-only Codex thread (`-s read-only --no-subagents -m " + cfg.model + " --effort " + cfg.gateEffort + " -i <screenshots>`). Proceed only with the contiguous footer `P0_COUNT: 0`, `P1_COUNT: 0`, `GATE_VERDICT: PASS` at EOF.",
    `   - ${R6_GATE_POLICY}`,
    "6. **Zero-Leak Publish**: Run `python scripts/secret_scan.py .` (must return `0 hits`) before committing and pushing.",
  ].join("\n");
}
