import { describe, expect, it, vi, afterEach } from "vitest";
import {
  SWIMLANES,
  STAGES,
  WORKFLOW_NODES,
  WORKFLOW_EDGES,
  MODEL_MATRIX,
  HARD_REDLINES,
  THREE_PARTY_CANVAS_WIDTH,
  THREE_PARTY_CANVAS_HEIGHT,
  THREE_PARTY_SUBZONES,
  THREE_PARTY_SWIMLANES,
  THREE_PARTY_STAGES,
  THREE_PARTY_NODES,
  THREE_PARTY_EDGES,
  THREE_PARTY_MODEL_MATRIX,
} from "../data/workflowData";
import { CASE_ROUNDS, BUG_HIGHLIGHTS } from "../data/caseReplayData";
import { DICTIONARY, t } from "../data/i18n";
import {
  DEFAULT_GENERATOR_CONFIG,
  generateHubKickoff,
  generatePowerShellScript,
  generateBashScript,
  generateSkillMarkdown,
  prepareDownloadContent,
  psSingleQuote,
} from "../utils/scriptGenerator";
import { probeLocalHealth } from "../utils/apiClient";
import { buildEdgeGeometry, evalCubicAt } from "../components/workflowGeometry";

const { readFileSync } = await vi.importActual<{
  readFileSync(path: string, encoding: "utf8"): string;
}>("node:fs");

afterEach(() => {
  vi.restoreAllMocks();
});

describe("workflowData & caseReplayData integrity", () => {
  it("defines exactly 4 swimlanes, 6 numbered stages, and 14 valid nodes with connected edges", () => {
    expect(SWIMLANES).toHaveLength(4);
    expect(STAGES.filter((s) => s.id !== "all")).toHaveLength(6);
    expect(WORKFLOW_NODES).toHaveLength(14);

    const nodeIds = new Set(WORKFLOW_NODES.map((n) => n.id));
    expect(nodeIds.size).toBe(14);
    for (let i = 1; i <= 14; i++) {
      expect(nodeIds.has(`N${String(i).padStart(2, "0")}`)).toBe(true);
    }

    const laneIds = new Set(SWIMLANES.map((l) => l.id));
    for (const node of WORKFLOW_NODES) {
      expect(laneIds.has(node.lane)).toBe(true);
      expect(node.stage).toBeGreaterThanOrEqual(1);
      expect(node.stage).toBeLessThanOrEqual(6);
    }

    for (const edge of WORKFLOW_EDGES) {
      expect(nodeIds.has(edge.from)).toBe(true);
      expect(nodeIds.has(edge.to)).toBe(true);
    }

    for (let stage = 1; stage <= 6; stage++) {
      expect(WORKFLOW_NODES.some((n) => n.stage === stage)).toBe(true);
    }
    expect(MODEL_MATRIX.length).toBeGreaterThanOrEqual(5);
    expect(HARD_REDLINES.length).toBeGreaterThanOrEqual(6);
    expect(HARD_REDLINES.some((r) => r.code === "R6")).toBe(true);
  });

  it.each([
    ["main", ["T06", "T07", "T13"]],
    ["main", ["T12", "T13"]],
    ["main", ["T16", "T13"]],
    ["feedback", ["T16", "T17"]],
    ["pass", ["T13", "T08", "T03"]],
  ] as const)("follows directed %s edges along %j", (kind, route) => {
    for (const [i, to] of route.slice(1).entries()) {
      expect(THREE_PARTY_EDGES).toContainEqual(expect.objectContaining({ from: route[i], to, kind }));
    }
  });

  it.each(["T06", "T12", "T16", "T02"])("routes gate rejection directly to %s", (to) => {
    const edge = THREE_PARTY_EDGES.find((e) => e.from === "T13" && e.to === to && e.kind === "reject");
    expect(edge?.label?.["zh-CN"]).toMatch(to === "T02" ? /3轮.*拍板/ : /P0\/P1.*打回/);
    expect(edge?.label?.["en-US"]).toMatch(to === "T02" ? /R3.*Owner/ : /P0\/P1.*Fix/);
  });

  it("defines valid Three-Party Workflow (4 swimlanes, 5 stages, 18 nodes T01..T18) with zero curve/card/label collisions in zh-CN and en-US", () => {
    expect(THREE_PARTY_SWIMLANES).toHaveLength(4);
    expect(THREE_PARTY_STAGES.filter((s) => s.id !== "all")).toHaveLength(5);
    expect(THREE_PARTY_NODES).toHaveLength(18);
    expect(THREE_PARTY_MODEL_MATRIX.length).toBeGreaterThanOrEqual(8);

    const byId = new Map(THREE_PARTY_NODES.map((n) => [n.id, n]));
    expect(byId.size).toBe(18);
    const laneIds = new Set(THREE_PARTY_SWIMLANES.map((l) => l.id));
    for (const node of THREE_PARTY_NODES) {
      expect(laneIds.has(node.lane)).toBe(true);
    }
    for (const edge of THREE_PARTY_EDGES) {
      expect(byId.has(edge.from)).toBe(true);
      expect(byId.has(edge.to)).toBe(true);
    }

    const pad = 1.5;
    const rectsOverlap = (
      a: { x1: number; y1: number; x2: number; y2: number },
      b: { x1: number; y1: number; x2: number; y2: number },
    ) => a.x1 < b.x2 && a.x2 > b.x1 && a.y1 < b.y2 && a.y2 > b.y1;

    for (const locale of ["zh-CN", "en-US"] as const) {
      const geoms = THREE_PARTY_EDGES.map((edge) => buildEdgeGeometry(edge, byId, locale));
      const pillRects = geoms.map((g) =>
        g.pillW > 0
          ? {
              id: g.edge.id,
              x1: g.lx - g.pillW / 2 - pad,
              y1: g.ly - g.pillH / 2 - pad,
              x2: g.lx + g.pillW / 2 + pad,
              y2: g.ly + g.pillH / 2 + pad,
            }
          : null,
      );

      const violations: string[] = [];
      // Reserve the left-aligned heading above the cards in each Gemini subzone.
      const headings = THREE_PARTY_SUBZONES.map(({ x, y }) => ({
        x1: x + 10, y1: y + 6, x2: x + 340, y2: y + 28,
      }));
      for (const pr of pillRects) {
        if (!pr) continue;
        if (headings.some((heading) => rectsOverlap(pr, heading))) {
          violations.push(`[3P ${locale}] Label ${pr.id} overlaps a subzone heading`);
        }
        if (pr.x1 < 0 || pr.y1 < 0 || pr.x2 > THREE_PARTY_CANVAS_WIDTH || pr.y2 > THREE_PARTY_CANVAS_HEIGHT) {
          violations.push(`[3P ${locale}] Label ${pr.id} leaves the canvas`);
        }
        for (const node of THREE_PARTY_NODES) {
          const nr = { x1: node.x, y1: node.y, x2: node.x + node.w, y2: node.y + node.h };
          if (rectsOverlap(pr, nr)) violations.push(`[3P ${locale}] Label ${pr.id} overlaps card ${node.id}`);
        }
      }
      for (let i = 0; i < pillRects.length; i++) {
        for (let j = i + 1; j < pillRects.length; j++) {
          const a = pillRects[i];
          const b = pillRects[j];
          if (!a || !b) continue;
          if (rectsOverlap(a, b)) violations.push(`[3P ${locale}] Labels ${a.id} and ${b.id} overlap`);
        }
      }
      for (const g of geoms) {
        for (let step = 0; step <= 200; step++) {
          const t = step / 200;
          const [px, py] = evalCubicAt(g.cubic, t);
          if (px < 0 || py < 0 || px > THREE_PARTY_CANVAS_WIDTH || py > THREE_PARTY_CANVAS_HEIGHT) {
            violations.push(`[3P ${locale}] Curve ${g.edge.id} leaves the canvas`);
          }
          if (headings.some(({ x1, y1, x2, y2 }) => px > x1 && px < x2 && py > y1 && py < y2)) {
            violations.push(`[3P ${locale}] Curve ${g.edge.id} crosses a subzone heading`);
          }
          if (step < 4 || step > 196) continue; // Allow the connector to touch its anchors.
          for (const node of THREE_PARTY_NODES) {
            if (px > node.x - 1 && px < node.x + node.w + 1 && py > node.y - 1 && py < node.y + node.h + 1) {
              violations.push(`[3P ${locale}] Curve ${g.edge.id} (${g.edge.from}->${g.edge.to}) hits card ${node.id} at (${px.toFixed(1)}, ${py.toFixed(1)})`);
            }
          }
          for (const pr of pillRects) {
            if (!pr || pr.id === g.edge.id) continue;
            if (px > pr.x1 && px < pr.x2 && py > pr.y1 && py < pr.y2) {
              violations.push(`[3P ${locale}] Curve ${g.edge.id} crosses label ${pr.id} at (${px.toFixed(1)}, ${py.toFixed(1)})`);
            }
          }
        }
      }
      expect(violations).toEqual([]);
    }
  });

  it("keeps all 16 Bezier connectors and localized label pills free of card/label intersections in BOTH zh-CN and en-US (R8-P1-12)", () => {
    const byId = new Map(WORKFLOW_NODES.map((n) => [n.id, n]));
    const pad = 1.5;
    const rectsOverlap = (
      a: { x1: number; y1: number; x2: number; y2: number },
      b: { x1: number; y1: number; x2: number; y2: number },
    ) => a.x1 < b.x2 && a.x2 > b.x1 && a.y1 < b.y2 && a.y2 > b.y1;

    for (const locale of ["zh-CN", "en-US"] as const) {
      const geoms = WORKFLOW_EDGES.map((edge) => buildEdgeGeometry(edge, byId, locale));
      const pillRects = geoms.map((g) =>
        g.pillW > 0
          ? {
              id: g.edge.id,
              x1: g.lx - g.pillW / 2 - pad,
              y1: g.ly - g.pillH / 2 - pad,
              x2: g.lx + g.pillW / 2 + pad,
              y2: g.ly + g.pillH / 2 + pad,
            }
          : null,
      );

      // 1. No label pill may intersect ANY node card (with safety padding)
      for (const pr of pillRects) {
        if (!pr) continue;
        for (const node of WORKFLOW_NODES) {
          const nr = { x1: node.x, y1: node.y, x2: node.x + node.w, y2: node.y + node.h };
          expect(
            rectsOverlap(pr, nr),
            `[${locale}] Label ${pr.id} overlaps card ${node.id}`,
          ).toBe(false);
        }
      }

      // 2. No two label pills may intersect each other
      for (let i = 0; i < pillRects.length; i++) {
        for (let j = i + 1; j < pillRects.length; j++) {
          const a = pillRects[i];
          const b = pillRects[j];
          if (!a || !b) continue;
          expect(
            rectsOverlap(a, b),
            `[${locale}] Labels ${a.id} and ${b.id} overlap`,
          ).toBe(false);
        }
      }

      // 3. No sampled point along any Bezier curve may pass through ANY node card OR any OTHER edge's label pill
      for (const g of geoms) {
        for (let step = 4; step <= 196; step++) {
          const t = step / 200;
          const [px, py] = evalCubicAt(g.cubic, t);
          for (const node of WORKFLOW_NODES) {
            const insideCard =
              px > node.x - 1 && px < node.x + node.w + 1 && py > node.y - 1 && py < node.y + node.h + 1;
            expect(
              insideCard,
              `[${locale}] Curve ${g.edge.id} (${g.edge.from}->${g.edge.to}) hits card ${node.id} at (${px.toFixed(1)}, ${py.toFixed(1)})`,
            ).toBe(false);
          }
          for (const pr of pillRects) {
            if (!pr || pr.id === g.edge.id) continue;
            const insideOtherPill = px > pr.x1 && px < pr.x2 && py > pr.y1 && py < pr.y2;
            expect(
              insideOtherPill,
              `[${locale}] Curve ${g.edge.id} crosses label ${pr.id} at (${px.toFixed(1)}, ${py.toFixed(1)})`,
            ).toBe(false);
          }
        }
      }
    }
  });

  it("includes anonymized R1..R4 + final verified case rounds and 4 bug highlights without private leaks", () => {
    expect(CASE_ROUNDS).toHaveLength(5);
    expect(BUG_HIGHLIGHTS).toHaveLength(4);
    const dumped = JSON.stringify({ CASE_ROUNDS, BUG_HIGHLIGHTS });
    // Generic zero-leak assertions (no personal domains/IPs hardcoded in test source!)
    expect(dumped).not.toMatch(/AIza[0-9A-Za-z_-]{20,}|gh[pousr]_[0-9A-Za-z]{20,}|BEGIN [A-Z ]*PRIVATE KEY|open\.feishu\.cn\/open-apis\/bot/i);
    expect(dumped).not.toMatch(/C:\\Users\\[^\\]+\\/i);
    expect(dumped).not.toMatch(/\b(?!127\.0\.0\.1\b)(?:\d{1,3}\.){3}\d{1,3}\b/);
  });
});

describe("i18n dictionary parity", () => {
  it("keeps exact key parity between zh-CN and en-US", () => {
    const zhKeys = Object.keys(DICTIONARY["zh-CN"]).sort();
    const enKeys = Object.keys(DICTIONARY["en-US"]).sort();
    expect(enKeys).toEqual(zhKeys);
    expect(t("zh-CN", "app.title").length).toBeGreaterThan(0);
    expect(t("en-US", "app.title").length).toBeGreaterThan(0);
  });
});

describe("scriptGenerator escaping and safety", () => {
  it("enforces per-track R6 stop-loss and binding arbitration in the Chinese kickoff", () => {
    const kickoff = generateHubKickoff(DEFAULT_GENERATOR_CONFIG, "zh-CN");
    expect(kickoff).toMatch(/R6.*按线.*计数/);
    expect(kickoff).toMatch(/P0\/P1.*打回原编写者/);
    expect(kickoff).toMatch(/第 3 轮.*强制止损/);
    expect(kickoff).toMatch(/编写方与审查方各自.*独立推荐.*负责人.*最终裁决/);
  });

  it.each([
    ["English kickoff", generateHubKickoff(DEFAULT_GENERATOR_CONFIG, "en-US")],
    ["generated skill", generateSkillMarkdown(DEFAULT_GENERATOR_CONFIG)],
    ["checked-in skill", readFileSync("../skills/codex-antigravity-hub/SKILL.md", "utf8")],
  ])("enforces R6 in the %s", (_, content) => {
    expect(content).toMatch(/R6.*count.*P0\/P1 rejection.*per track/i);
    expect(content).toMatch(/return.*owning author/i);
    expect(content).toMatch(/Round 3.*mandatory stop-loss/i);
    expect(content).toMatch(/author and reviewer.*each submit.*independent recommendation.*Owner for binding arbitration/i);
    expect(content).not.toMatch(/P0\/P1.*until.*PASS/i);
  });

  it("safely quotes paths containing spaces, dollar signs, backticks, trailing slashes, and single quotes", () => {
    const tricky = {
      ...DEFAULT_GENERATOR_CONFIG,
      projectName: 'demo "$(whoami)" app',
      workspacePath: "E:\\My Projects\\demo's $1 `test`\\",
      trackAGlobs: "web/**, docker/**",
      trackBGlobs: "backend/**",
      screenshots: "docs/images/desktop.png, /tmp/abs-mobile.png",
    };

    const psGate = generatePowerShellScript(tricky, "final_gate");
    // PowerShell single-quoted string escapes ' as '', treats $ and ` literally, and trims trailing backslash!
    expect(psGate).toContain("'E:\\My Projects\\demo''s $1 `test`'");
    expect(psGate).toContain("$OutputEncoding = [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)");
    expect(psGate).toContain("Get-AppxPackage -Name 'OpenAI.Codex'");
    expect(psGate).toContain("--header-file");
    expect(psGate).toContain("Resolve-Path -LiteralPath");
    expect(psGate).toContain("'-s', 'read-only', '--no-subagents'");
    expect(psGate).toContain("GATE_VERDICT: PASS");
    expect(psGate).toContain("-o");

    const bashGate = generateBashScript(tricky, "final_gate");
    expect(bashGate).toContain("'E:\\My Projects\\demo'\"'\"'s $1 `test`'");
    expect(bashGate).toContain("'Final Code & Visual Gate for demo \"$(whoami)\" app.");
    expect(bashGate).toContain('VAL_ARGS+=(--screenshot "$img")');
    expect(bashGate).toContain("-s read-only --no-subagents");
    expect(bashGate).toContain("P0_COUNT:");

    const kickoff = generateHubKickoff(tricky, "zh-CN");
    expect(kickoff).toContain('demo "$(whoami)" app');
    expect(kickoff).toContain("GATE_VERDICT: PASS");

    const skill = generateSkillMarkdown(tricky);
    expect(skill).toContain("name: codex-antigravity-hub");
    expect(skill).toContain("gpt-6.3-astra");
  });

  it("uses private unique per-run temp dirs with cleanup (P1-07) and handles PowerShell 5.1 Unicode BOM + curly quotes (P1-08)", () => {
    const unicodeCfg = {
      ...DEFAULT_GENERATOR_CONFIG,
      projectName: "中文项目",
      workspacePath: "E:\\项目\\a'b\u2018c\u2019d\u201ae\u201bf",
      screenshots: "docs/images/desktop.png, /abs/shot.png",
    };

    // P1-08: psSingleQuote doubles ASCII ' and all four PS 5.1 curly single-quote delimiters
    const quoted = psSingleQuote("a'b\u2018c\u2019d\u201ae\u201bf");
    expect(quoted).toBe("'a''b\u2018\u2018c\u2019\u2019d\u201a\u201ae\u201b\u201bf'");

    // P1-08: prepareDownloadContent adds UTF-8 BOM only for .ps1 scripts
    const psGate = generatePowerShellScript(unicodeCfg, "final_gate");
    const psDev = generatePowerShellScript(unicodeCfg, "track_dev");
    const bashGate = generateBashScript(unicodeCfg, "final_gate");
    const bashDev = generateBashScript(unicodeCfg, "track_dev");
    expect(prepareDownloadContent(psGate, "run-final-gate.ps1").startsWith("\uFEFF")).toBe(true);
    expect(prepareDownloadContent(bashGate, "run-final-gate.sh").startsWith("\uFEFF")).toBe(false);

    // P1-07: No shared fixed temp bundle filenames; unique private per-run temp dirs + guaranteed cleanup!
    for (const ps of [psGate, psDev]) {
      expect(ps).not.toContain("codex_final_gate_bundle.txt");
      expect(ps).not.toContain("codex_track_a_prompt.txt");
      expect(ps).toContain("[guid]::NewGuid()");
      expect(ps).toContain("finally {");
      expect(ps).toContain("Remove-Item -LiteralPath $runTmpDir -Recurse -Force");
    }
    for (const sh of [bashGate, bashDev]) {
      expect(sh).not.toContain("/tmp/codex_final_gate_bundle.txt");
      expect(sh).not.toContain("XXXXXX.md");
      expect(sh).toContain("mktemp -d");
      expect(sh).toContain("chmod 700");
      expect(sh).toContain("trap 'rm -rf \"$RUN_TMP\"' EXIT");
    }
    // P1-07: Bash 3.2 safe empty screenshot expansion under set -u
    const bashNoShots = generateBashScript({ ...unicodeCfg, screenshots: "" }, "final_gate");
    expect(bashNoShots).not.toContain('"${IMG_ARGS[@]}"');

    // P1-06 (R3) & R6-P1-09/R6-P1-10: Generated PowerShell scripts write authoritative CLI output to private $privateReport,
    // capture UTF-8 logs without PS 5.1 UTF-16LE *> redirection, and never rely on suppressing stale $outReport deletion!
    for (const ps of [psGate, psDev]) {
      expect(ps).toContain("$privateReport = Join-Path $runTmpDir 'report.md'");
      expect(ps).not.toContain("*> $runLog");
      expect(ps).not.toContain("Remove-Item -LiteralPath $outReport -Force -ErrorAction SilentlyContinue");
    }

    // R6-P1-05: Generated Bash script MUST execute screenshot validation synchronously (NO process substitution `< <(python3 ...)`)
    // and assert resolved count matches requested count before invoking Codex!
    expect(bashGate).not.toContain("< <(python3");
    expect(bashGate).toContain('"$RESOLVED_COUNT" -ne "${#SCREENSHOTS[@]}"');

    // P1-06 & P1-07 (R4): N09 copyable command uses guarded dispatcher (no stale gate.txt / POSIX < redirection),
    // and DEFAULT_GENERATOR_CONFIG.bundleGlobs covers BOTH Track A and Track B (including server/**/*.py)!
    const n09 = WORKFLOW_NODES.find((n) => n.id === "N09");
    expect(n09).toBeDefined();
    expect(n09!.snippet).not.toContain("gate.txt");
    expect(n09!.snippet).not.toContain("< ");
    expect(n09!.snippet).toContain("dispatch-codex.ps1");
    expect(n09!.snippet).toContain("dispatch-codex.sh");
    expect(DEFAULT_GENERATOR_CONFIG.bundleGlobs).toContain("server/**/*.py");
    expect(DEFAULT_GENERATOR_CONFIG.bundleGlobs).toContain("backend/**/*.py");
    expect(DEFAULT_GENERATOR_CONFIG.bundleGlobs).toContain("web/src/**/*.tsx");

    // P1-06 & P1-07 (R5): Generated final_gate scripts validate images, enforce verify_gate.py authoritative verdict exit codes,
    // and avoid duplicate stdout verdict emission!
    expect(psGate).toContain("verify_gate.py");
    expect(psGate).toContain("VISUAL_GATE: PASS");
    expect(bashGate).toContain("verify_gate.py");
    expect(bashGate).toContain("VISUAL_GATE: PASS");
  });
});

describe("apiClient dual-mode health probe", () => {
  it("short-circuits without firing a 404 fetch on *.github.io hosts", async () => {
    const spy = vi.fn();
    vi.stubGlobal("fetch", spy);
    const origLoc = window.location;
    Object.defineProperty(window, "location", {
      value: { ...origLoc, hostname: "hr1201.github.io" },
      configurable: true,
    });
    try {
      const res = await probeLocalHealth();
      expect(res.connected).toBe(false);
      expect(spy).not.toHaveBeenCalled();
    } finally {
      Object.defineProperty(window, "location", { value: origLoc, configurable: true });
    }
  });
  it("stays in static preview mode when GitHub Pages returns HTML 200 or network error", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(
        new Response("<!doctype html><html><body>SPA</body></html>", {
          status: 200,
          headers: { "Content-Type": "text/html" },
        }),
      ),
    );
    const resHtml = await probeLocalHealth();
    expect(resHtml.connected).toBe(false);

    vi.stubGlobal("fetch", vi.fn().mockRejectedValueOnce(new TypeError("offline")));
    const resErr = await probeLocalHealth();
    expect(resErr.connected).toBe(false);
  });

  it("unlocks local console mode when /api/health returns valid JSON with mode=local", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ok: true,
            mode: "local",
            version: "1.0.0",
            platform: "Windows",
            python_version: "3.12.16",
            codex_found: true,
            codex_path: "codex.exe",
            codex_version: "0.180.0",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );
    const res = await probeLocalHealth();
    expect(res.connected).toBe(true);
    expect(res.codex_found).toBe(true);
    expect(res.version).toBe("1.0.0");
  });
});
