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
  bundleGlobs: "backend/**/*.py, web/src/**/*.ts, web/src/**/*.tsx, docker/**, .github/workflows/*.yml",
};

/** PowerShell single-quoted string literal: $ and ` are literal; only ' is doubled as '' */
export function psSingleQuote(value: string): string {
  return "'" + value.replace(/'/g, "''") + "'";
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

export function generateHubKickoff(cfg: GeneratorConfig, locale: Locale): string {
  if (locale === "en-US") {
    return [
      `Use the Six-Stage Codex × Antigravity Hub workflow to build "${cfg.projectName}" in ${cfg.workspacePath}:`,
      `1. Draft a versioned Design Spec + Contract Lock and dispatch a read-only Codex blind review (${cfg.model} · ${cfg.devEffort}, ≤2 rounds), then pause for my approval.`,
      `2. Once approved, enforce zero-overlap ownership: Track A (${cfg.trackAGlobs}) dispatched to local Codex (${cfg.model} · ${cfg.devEffort}), Track B (${cfg.trackBGlobs}) implemented in parallel by Hub.`,
      `3. After both tracks pass typecheck/tests/build with exit 0, boot the real single-port app and capture live desktop + mobile Playwright screenshots (${cfg.screenshots}) asserting zero console/page/network errors.`,
      `4. Open a brand-new read-only Codex Final Gate thread (${cfg.model} · ${cfg.gateEffort}, --no-subagents) with the bundled source + screenshots (-i). Loop back any P0/P1 with reproducing TDD tests until P0_COUNT: 0, P1_COUNT: 0, and GATE_VERDICT: PASS.`,
      `5. Run a zero-leak secret scan across all tracked files before committing, publishing, and reporting back.`,
    ].join("\n");
  }

  return [
    `请使用「Codex × Antigravity 六阶段 Hub 协作方案」在 ${cfg.workspacePath} 构建「${cfg.projectName}」：`,
    `1. 先输出带版本号的设计方案与锁定契约（Contract Lock），并调用本地 Codex（${cfg.model} · ${cfg.devEffort}，-s read-only）做 ≤2 轮独立盲评，补齐边界漏洞后发我拍板确认；`,
    `2. 拍板后划定零重叠目录所有权：Track A（${cfg.trackAGlobs}）派发给本地 Codex（${cfg.model} · ${cfg.devEffort}），Track B（${cfg.trackBGlobs}）由你并行实施；`,
    `3. 双线均跑通各自 typecheck / 单测 / 构建（退出码 0）后，启动真实单端口服务做桌面端与移动端 Playwright 实渲验收并保存截图（${cfg.screenshots}），确保零控制台与网络报错；`,
    `4. 新开完全独立的 Codex 终审线程（${cfg.model} · ${cfg.gateEffort}，-s read-only --no-subagents），通过 stdin 打包全量核心源码并附带 -i 实渲图；若存在任何 P0/P1，按归属打回修复并补齐复现回归测试，直到输出 P0_COUNT: 0、P1_COUNT: 0、GATE_VERDICT: PASS；`,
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
    "$OutputEncoding = [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)",
    "$cx = if ($env:CODEX_BIN -and (Test-Path -LiteralPath $env:CODEX_BIN)) { $env:CODEX_BIN } else { $null }",
    "if (-not $cx) { $cx = (Get-Command codex -ErrorAction SilentlyContinue).Source }",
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
      `$outReport = Join-Path $env:TEMP '${safeProj}_track_a_report.md'`,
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
      "$tmp = Join-Path $env:TEMP 'codex_track_a_prompt.txt'",
      "[System.IO.File]::WriteAllText($tmp, $prompt, (New-Object System.Text.UTF8Encoding($false)))",
      `Get-Content -LiteralPath $tmp -Raw -Encoding UTF8 | & $cx exec --skip-git-repo-check -C $ws -m ${modelLit} --effort ${psSingleQuote(cfg.devEffort)} --approve-for-me -o $outReport -`,
      "$ec = $LASTEXITCODE",
      "Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue",
      "if (Test-Path -LiteralPath $outReport) { Get-Content -LiteralPath $outReport -Raw -Encoding UTF8 }",
      "exit $ec",
    ].join("\n");
  }

  const imgArray = images.map((img) => `  ${psSingleQuote(img)}`).join(",\n");
  const globArgs = globs.map((g) => psSingleQuote(g)).join(", ");

  return [
    "# Windows PowerShell 5.1 — Fresh-Thread Codex Final Code & Visual Gate",
    ...psCodexLookupLines(),
    `$ws = ${wsLit}`,
    "$pkg = Join-Path $env:TEMP 'codex_final_gate_bundle.txt'",
    "$hdrFile = Join-Path $env:TEMP 'codex_final_gate_header.txt'",
    `$outReport = Join-Path $env:TEMP '${safeProj}_gate_report.md'`,
    "",
    "# 1. Bundle source files via stdin to avoid Windows read-only nested-shell errors",
    `$globs = @(${globArgs})`,
    "$header = @'",
    `You are the sole Final Code & Visual Gate (${cfg.model} · ${cfg.gateEffort}) for ${cfg.projectName.replace(/\r?\n/g, " ")}.`,
    "Inspect all bundled source files and attached screenshots (-i) for P0/P1 release blockers.",
    "End your report with exact machine-readable footer lines:",
    "P0_COUNT: <int>",
    "P1_COUNT: <int>",
    "GATE_VERDICT: PASS  (ONLY if 0 P0 and 0 P1) OR GATE_VERDICT: FAIL",
    "'@",
    "[System.IO.File]::WriteAllText($hdrFile, $header, (New-Object System.Text.UTF8Encoding($false)))",
    "python scripts/bundle_gate.py --workspace $ws --out $pkg --include ($globs -join ',') --header-file $hdrFile",
    "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }",
    "",
    "# 2. Invoke fresh read-only Codex thread with -i screenshots",
    `$argsList = @('exec', '--skip-git-repo-check', '-C', $ws, '-s', 'read-only', '--no-subagents', '-m', ${modelLit}, '--effort', ${psSingleQuote(cfg.gateEffort)})`,
    ...(images.length > 0
      ? [
          "$screenshots = @(",
          imgArray,
          ")",
          "foreach ($img in $screenshots) {",
          "  $fullImg = if ([System.IO.Path]::IsPathRooted($img)) { $img } else { Join-Path $ws $img }",
          "  $argsList += @('-i', $fullImg)",
          "}",
        ]
      : []),
    "$argsList += @('-o', $outReport, '-')",
    "Get-Content -LiteralPath $pkg -Raw -Encoding UTF8 | & $cx @argsList",
    "$ec = $LASTEXITCODE",
    "Remove-Item -LiteralPath $hdrFile -Force -ErrorAction SilentlyContinue",
    "if (Test-Path -LiteralPath $outReport) { Get-Content -LiteralPath $outReport -Raw -Encoding UTF8 }",
    "exit $ec",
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
      `OUT="/tmp/${safeProj}_track_a_report.md"`,
      `codex exec --skip-git-repo-check -C "$WS" -m ${modelLit} --effort ${shSingleQuote(cfg.devEffort)} --approve-for-me -o "$OUT" - <<'HUB_PROMPT_EOF'`,
      `You are Track A (Codex Dev · ${cfg.model} · ${cfg.devEffort}) for ${cfg.projectName.replace(/\r?\n/g, " ")}.`,
      `ONLY edit inside: ${cfg.trackAGlobs.replace(/\r?\n/g, " ")}`,
      `Do NOT touch: ${cfg.trackBGlobs.replace(/\r?\n/g, " ")}`,
      "Run typecheck, unit tests, and production build; confirm ALL exit 0.",
      "HUB_PROMPT_EOF",
      'cat "$OUT"',
    ].join("\n");
  }

  const headerText = `Final Code & Visual Gate for ${cfg.projectName.replace(/\r?\n/g, " ")}. End with exact lines:\nP0_COUNT: <int>\nP1_COUNT: <int>\nGATE_VERDICT: PASS|FAIL`;
  const imgLines = images.length > 0
    ? [
        `SCREENSHOTS=(${images.map((img) => shSingleQuote(img)).join(" ")})`,
        "IMG_ARGS=()",
        'for img in "${SCREENSHOTS[@]}"; do',
        '  case "$img" in',
        '    /*) IMG_ARGS+=(-i "$img") ;;',
        '    *) IMG_ARGS+=(-i "$WS/$img") ;;',
        "  esac",
        "done",
      ]
    : ["IMG_ARGS=()"];

  return [
    "#!/usr/bin/env bash",
    "set -euo pipefail",
    `WS=${wsLit}`,
    'PKG="/tmp/codex_final_gate_bundle.txt"',
    `OUT="/tmp/${safeProj}_gate_report.md"`,
    `python3 scripts/bundle_gate.py --workspace "$WS" --out "$PKG" --include ${shSingleQuote(globs)} --header ${shSingleQuote(headerText)}`,
    ...imgLines,
    `codex exec --skip-git-repo-check -C "$WS" -s read-only --no-subagents -m ${modelLit} --effort ${shSingleQuote(cfg.gateEffort)} "\${IMG_ARGS[@]}" -o "$OUT" - < "$PKG"`,
    'cat "$OUT"',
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
    "5. **Fresh-Thread xhigh Final Gate**: Bundle source via stdin (`scripts/bundle_gate.py`) and launch a brand-new read-only Codex thread (`-s read-only --no-subagents -m " + cfg.model + " --effort " + cfg.gateEffort + " -i <screenshots>`). Require exact footer lines `P0_COUNT`, `P1_COUNT`, and `GATE_VERDICT: PASS|FAIL`. Loop back any P0/P1 with reproducing TDD regressions until `PASS`.",
    "6. **Zero-Leak Publish**: Run `python scripts/secret_scan.py .` (must return `0 hits`) before committing and pushing.",
  ].join("\n");
}
