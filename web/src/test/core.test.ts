import { describe, expect, it, vi, afterEach } from "vitest";
import { SWIMLANES, STAGES, WORKFLOW_NODES, WORKFLOW_EDGES, MODEL_MATRIX, HARD_REDLINES } from "../data/workflowData";
import { CASE_ROUNDS, BUG_HIGHLIGHTS } from "../data/caseReplayData";
import { DICTIONARY, t } from "../data/i18n";
import {
  DEFAULT_GENERATOR_CONFIG,
  generateHubKickoff,
  generatePowerShellScript,
  generateBashScript,
  generateSkillMarkdown,
} from "../utils/scriptGenerator";
import { probeLocalHealth } from "../utils/apiClient";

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
    expect(HARD_REDLINES.length).toBeGreaterThanOrEqual(5);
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
    expect(psGate).toContain("IsPathRooted");
    expect(psGate).toContain("'-s', 'read-only', '--no-subagents'");
    expect(psGate).toContain("GATE_VERDICT: PASS");
    expect(psGate).toContain("-o");

    const bashGate = generateBashScript(tricky, "final_gate");
    expect(bashGate).toContain("'E:\\My Projects\\demo'\"'\"'s $1 `test`'");
    expect(bashGate).toContain("'Final Code & Visual Gate for demo \"$(whoami)\" app.");
    expect(bashGate).toContain("/*)");
    expect(bashGate).toContain("-s read-only --no-subagents");
    expect(bashGate).toContain("P0_COUNT:");

    const kickoff = generateHubKickoff(tricky, "zh-CN");
    expect(kickoff).toContain('demo "$(whoami)" app');
    expect(kickoff).toContain("GATE_VERDICT: PASS");

    const skill = generateSkillMarkdown(tricky);
    expect(skill).toContain("name: codex-antigravity-hub");
    expect(skill).toContain("gpt-6.3-astra");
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
