import { describe, expect, it, vi, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import App from "../App";

function mockStaticMode() {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response("<!doctype html><html></html>", {
        status: 200,
        headers: { "Content-Type": "text/html" },
      }),
    ),
  );
}

function mockLocalMode() {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/health")) {
        return new Response(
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
        );
      }
      if (url.includes("/api/runs")) {
        return new Response(JSON.stringify({ ok: true, runs: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/api/secret-scan")) {
        return new Response(
          JSON.stringify({ ok: true, scanned_files: 42, hit_count: 0, truncated: false, hits: [] }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response("{}", { status: 404, headers: { "Content-Type": "application/json" } });
    }),
  );
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Codex x Antigravity Hub interactive UI", () => {
  it("renders all 14 nodes on Workflow Atlas, opens NodeInspector on click, and opens ModelRedlinesModal", async () => {
    mockStaticMode();
    render(<App />);

    await waitFor(() => expect(screen.getByText("GitHub Pages 预览模式")).toBeInTheDocument());
    expect(screen.getAllByTestId(/^workflow-node-N\d{2}$/)).toHaveLength(14);

    // Click Final Gate node N09 -> opens inspector showing xhigh & read-only
    fireEvent.click(screen.getByTestId("workflow-node-N09"));
    expect(screen.getByTestId("node-inspector")).toBeInTheDocument();
    expect(screen.getByTestId("node-inspector")).toHaveTextContent("gpt-6.3-astra");
    expect(screen.getByTestId("node-inspector")).toHaveTextContent("xhigh");

    // Open Model & Redlines modal
    fireEvent.click(screen.getByRole("button", { name: /红线与模型总表/ }));
    const modal = screen.getByTestId("model-redlines-modal");
    expect(modal).toBeInTheDocument();
    fireEvent.click(within(modal).getByRole("button", { name: /关闭/ }));
    expect(screen.queryByTestId("model-redlines-modal")).toBeNull();
  });

  it("switches zh-CN to en-US in place without issuing extra network requests", async () => {
    mockStaticMode();
    const fetchSpy = vi.mocked(fetch);
    render(<App />);
    await waitFor(() => expect(screen.getByText("交互流程地图")).toBeInTheDocument());
    const callsBefore = fetchSpy.mock.calls.length;

    fireEvent.click(screen.getByTestId("locale-toggle"));
    expect(screen.getByText("Workflow Atlas")).toBeInTheDocument();
    expect(screen.getByText("Prompt & Script Studio")).toBeInTheDocument();
    expect(fetchSpy.mock.calls.length).toBe(callsBefore);
  });

  it("updates generated scripts live inside Prompt Studio", async () => {
    mockStaticMode();
    render(<App />);
    await waitFor(() => expect(screen.getByText("GitHub Pages 预览模式")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /提示词与脚本工坊/ }));

    const projInput = screen.getByLabelText(/项目名称/);
    fireEvent.change(projInput, { target: { value: "rocket-studio" } });
    expect(screen.getByTestId("studio-output")).toHaveTextContent("rocket-studio");

    fireEvent.click(screen.getByRole("button", { name: /PowerShell · xhigh 终审/ }));
    expect(screen.getByTestId("studio-output")).toHaveTextContent("GATE_VERDICT: PASS");
  });

  it("steps through multi-round Gate Case Replay cleanly", async () => {
    mockStaticMode();
    render(<App />);
    await waitFor(() => expect(screen.getByText("GitHub Pages 预览模式")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /多轮终审实战回放/ }));

    expect(screen.getByText("Round 1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Round 4/ }));
    expect(screen.getByText("Round 4 · GATE_VERDICT: FAIL")).toBeInTheDocument();
    expect(screen.getAllByText(/1e309/).length).toBeGreaterThanOrEqual(1);
  });

  it("shows zero-error static banner on GitHub Pages and unlocks real controls when local server is connected", async () => {
    mockStaticMode();
    const { unmount } = render(<App />);
    await waitFor(() => expect(screen.getByText("GitHub Pages 预览模式")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /本地控制台/ }));
    expect(screen.getByText(/python server\/hub\.py/)).toBeInTheDocument();
    unmount();

    mockLocalMode();
    render(<App />);
    await waitFor(() => expect(screen.getByText("本地控制台已连接")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /本地控制台/ }));
    expect(screen.getByRole("button", { name: /启动本地 Codex 任务/ })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /开始扫描工作区/ }));
    await waitFor(() => expect(screen.getByText(/42/)).toBeInTheDocument());
  });

  it("renders a visible warning rather than green pass when secret scan is incomplete (P1-08)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/health")) {
          return new Response(
            JSON.stringify({ ok: true, mode: "local", version: "1.0.0", platform: "Windows", python_version: "3.12.16", codex_found: true }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/runs")) {
          return new Response(JSON.stringify({ ok: true, runs: [] }), { status: 200, headers: { "Content-Type": "application/json" } });
        }
        if (url.includes("/api/secret-scan")) {
          return new Response(
            JSON.stringify({ ok: true, scanned_files: 5, hit_count: 0, truncated: false, complete: false, unreadable_count: 2, unreadable_paths: ["locked/a.py"], hits: [] }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        return new Response("{}", { status: 404, headers: { "Content-Type": "application/json" } });
      }),
    );
    render(<App />);
    await waitFor(() => expect(screen.getByText("本地控制台已连接")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /本地控制台/ }));
    fireEvent.click(screen.getByRole("button", { name: /开始扫描工作区/ }));
    const badge = await waitFor(() => screen.getByTestId("secret-scan-result"));
    expect(badge.className).toContain("amber");
    expect(badge).toHaveTextContent(/Incomplete|未完成/);
  });

  it("clears stale scan results on workspace change and prevents slow old scan from overwriting newer findings (P1-08 R3)", async () => {
    let resolveScanA!: (res: Response) => void;
    let resolveScanB!: (res: Response) => void;
    let scanCalls = 0;

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/health")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({ ok: true, mode: "local", version: "1.0.0", platform: "Windows", python_version: "3.12.16", codex_found: true }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            ),
          );
        }
        if (url.includes("/api/runs")) {
          return Promise.resolve(
            new Response(JSON.stringify({ ok: true, runs: [] }), { status: 200, headers: { "Content-Type": "application/json" } }),
          );
        }
        if (url.includes("/api/secret-scan")) {
          scanCalls += 1;
          if (scanCalls === 1) {
            return new Promise<Response>((res) => {
              resolveScanA = res;
            });
          }
          return new Promise<Response>((res) => {
            resolveScanB = res;
          });
        }
        return Promise.resolve(new Response("{}", { status: 404, headers: { "Content-Type": "application/json" } }));
      }),
    );

    render(<App />);
    await waitFor(() => expect(screen.getByText("本地控制台已连接")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /本地控制台/ }));

    const wsInput = screen.getByDisplayValue(".");
    fireEvent.change(wsInput, { target: { value: "/workspace-a" } });
    fireEvent.click(screen.getByRole("button", { name: /开始扫描工作区/ }));

    // Switch workspace to B before scan A resolves, then trigger scan B
    fireEvent.change(wsInput, { target: { value: "/workspace-b" } });
    fireEvent.click(screen.getByRole("button", { name: /开始扫描工作区/ }));

    // Scan B resolves FIRST with 1 hit (rose warning)
    resolveScanB(
      new Response(
        JSON.stringify({
          ok: true,
          scanned_files: 10,
          hit_count: 1,
          truncated: false,
          complete: true,
          unreadable_count: 0,
          unreadable_paths: [],
          hits: [{ rule: "google_api_key", file: "b.ts", line: 3 }],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    const badgeB = await waitFor(() => screen.getByTestId("secret-scan-result"));
    expect(badgeB).toHaveTextContent("1 hits");
    expect(badgeB.className).toContain("rose");

    // Now stale Scan A resolves cleanly (0 hits) -> MUST NOT overwrite Scan B's 1-hit finding!
    resolveScanA(
      new Response(
        JSON.stringify({
          ok: true,
          scanned_files: 5,
          hit_count: 0,
          truncated: false,
          complete: true,
          unreadable_count: 0,
          unreadable_paths: [],
          hits: [],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    await new Promise((r) => setTimeout(r, 30));
    expect(screen.getByTestId("secret-scan-result")).toHaveTextContent("1 hits");
    expect(screen.getByTestId("secret-scan-result").className).toContain("rose");

    // Changing workspace again immediately clears stale scan results
    fireEvent.change(wsInput, { target: { value: "/workspace-c" } });
    expect(screen.queryByTestId("secret-scan-result")).toBeNull();
  });

  it("updates default prompt on mode switch and hides gate PASS badge for non-final_gate runs (P1-05 R4)", async () => {
    const devRun = {
      id: "run_dev_1",
      mode: "track_dev",
      workspace: "/ws",
      model: "gpt-6.3-astra",
      effort: "high",
      allow_write: true,
      bundled_files: 0,
      bundled_bytes: 0,
      screenshots: [],
      status: "completed",
      exit_code: 0,
      verdict: "PASS",
      p0_count: 0,
      p1_count: 0,
      error: null,
      created_at: "2026-12-25T00:00:00Z",
      finished_at: "2026-12-25T00:00:01Z",
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/health")) {
          return new Response(
            JSON.stringify({ ok: true, mode: "local", version: "1.0.0", platform: "Windows", python_version: "3.12.16", codex_found: true }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.endsWith("/api/runs")) {
          return new Response(JSON.stringify({ ok: true, runs: [devRun] }), { status: 200, headers: { "Content-Type": "application/json" } });
        }
        if (url.includes("/api/runs/run_dev_1")) {
          return new Response(
            JSON.stringify({ ok: true, run: devRun, report_markdown: "Done", log_tail: [] }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        return new Response("{}", { status: 404, headers: { "Content-Type": "application/json" } });
      }),
    );

    render(<App />);
    await waitFor(() => expect(screen.getByText("本地控制台已连接")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /本地控制台/ }));
    await waitFor(() => expect(screen.getByText("run_dev_1")).toBeInTheDocument());
    // Must NEVER display GATE_VERDICT: PASS for a non-final_gate run!
    expect(screen.queryByText(/^GATE_VERDICT:\s*PASS$/)).toBeNull();

    // Switching mode to blind_review switches default prompt away from GATE_VERDICT audit template
    const modeSelect = screen.getAllByRole("combobox")[0];
    fireEvent.change(modeSelect, { target: { value: "blind_review" } });
    expect(screen.queryByDisplayValue(/GATE_VERDICT/)).toBeNull();
  });

  it("synchronizes run history when a run completes between listRuns and getRunDetail and retries failed detail fetch (R9-P1-08)", async () => {
    const runningMeta = {
      id: "run_race_1",
      mode: "final_gate",
      workspace: "/ws",
      model: "gpt-6.3-astra",
      effort: "xhigh",
      allow_write: false,
      bundled_files: 3,
      bundled_bytes: 1200,
      screenshots: [],
      status: "running",
      exit_code: null,
      verdict: null,
      p0_count: null,
      p1_count: null,
      error: null,
      created_at: "2026-12-26T00:00:00Z",
      finished_at: null,
    };
    const completedMeta = {
      ...runningMeta,
      status: "completed",
      exit_code: 0,
      verdict: "PASS",
      p0_count: 0,
      p1_count: 0,
      finished_at: "2026-12-26T00:00:05Z",
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/health")) {
          return new Response(
            JSON.stringify({ ok: true, mode: "local", version: "1.0.0", platform: "Windows", python_version: "3.12.16", codex_found: true }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.endsWith("/api/runs")) {
          // Stale list still shows running!
          return new Response(JSON.stringify({ ok: true, runs: [runningMeta] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url.includes("/api/runs/run_race_1")) {
          // Authoritative detail already completed!
          return new Response(
            JSON.stringify({ ok: true, run: completedMeta, report_markdown: "P0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS", log_tail: ["done"] }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        return new Response("{}", { status: 404, headers: { "Content-Type": "application/json" } });
      }),
    );

    render(<App />);
    await waitFor(() => expect(screen.getByText("本地控制台已连接")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /本地控制台/ }));
    await waitFor(() => expect(screen.getByText("GATE_VERDICT: PASS")).toBeInTheDocument());
    // The history pill button for run_race_1 MUST reflect `completed`, NOT stale `running`!
    const historyBtn = screen.getByRole("button", { name: /run_race_1/ });
    expect(historyBtn).toHaveTextContent(/completed/i);
    expect(historyBtn).not.toHaveTextContent(/running/i);
  });

  it("retries initial getRunDetail failure and reconciles authoritative terminal state (R9-P1-08)", async () => {
    const runningMeta = {
      id: "run_retry_1",
      mode: "final_gate",
      workspace: "/ws",
      model: "gpt-6.3-astra",
      effort: "xhigh",
      allow_write: false,
      bundled_files: 2,
      bundled_bytes: 800,
      screenshots: [],
      status: "running",
      exit_code: null,
      verdict: null,
      p0_count: null,
      p1_count: null,
      error: null,
      created_at: "2026-12-26T00:00:00Z",
      finished_at: null,
    };
    const completedMeta = {
      ...runningMeta,
      status: "completed",
      exit_code: 0,
      verdict: "PASS",
      p0_count: 0,
      p1_count: 0,
      finished_at: "2026-12-26T00:00:04Z",
    };
    let detailCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/health")) {
          return new Response(
            JSON.stringify({ ok: true, mode: "local", version: "1.0.0", platform: "Windows", python_version: "3.12.16", codex_found: true }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.endsWith("/api/runs")) {
          return new Response(JSON.stringify({ ok: true, runs: [runningMeta] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url.includes("/api/runs/run_retry_1")) {
          detailCalls += 1;
          if (detailCalls === 1) {
            return new Response(JSON.stringify({ ok: false, error: "transient blip" }), {
              status: 503,
              headers: { "Content-Type": "application/json" },
            });
          }
          return new Response(
            JSON.stringify({ ok: true, run: completedMeta, report_markdown: "P0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS", log_tail: ["ok"] }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        return new Response("{}", { status: 404, headers: { "Content-Type": "application/json" } });
      }),
    );

    render(<App />);
    await waitFor(() => expect(screen.getByText("本地控制台已连接")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /本地控制台/ }));
    await waitFor(() => expect(screen.getByText("GATE_VERDICT: PASS")).toBeInTheDocument(), { timeout: 5000 });
    expect(detailCalls).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole("button", { name: /run_retry_1/ })).toHaveTextContent(/completed/i);
  });

  it("ignores late cancelRun(A) response for selectedRun after user switches to run B (R10-P1-07)", async () => {
    const runARunning = {
      id: "run_alpha_1",
      mode: "final_gate",
      workspace: "/ws",
      model: "gpt-6.3-astra",
      effort: "xhigh",
      allow_write: false,
      bundled_files: 3,
      bundled_bytes: 1200,
      screenshots: [],
      status: "running",
      exit_code: null,
      verdict: null,
      p0_count: null,
      p1_count: null,
      error: null,
      created_at: "2026-12-26T00:00:02Z",
      finished_at: null,
    };
    const runACompletedPass = {
      ...runARunning,
      status: "completed",
      exit_code: 0,
      verdict: "PASS",
      p0_count: 0,
      p1_count: 0,
      finished_at: "2026-12-26T00:00:05Z",
    };
    const runBFailed = {
      id: "run_beta_2",
      mode: "final_gate",
      workspace: "/ws",
      model: "gpt-6.3-astra",
      effort: "xhigh",
      allow_write: false,
      bundled_files: 3,
      bundled_bytes: 1200,
      screenshots: [],
      status: "failed",
      exit_code: 1,
      verdict: "FAIL",
      p0_count: 1,
      p1_count: 2,
      error: "Gate failed",
      created_at: "2026-12-26T00:00:01Z",
      finished_at: "2026-12-26T00:00:03Z",
    };

    class MockEventSource {
      addEventListener() {}
      close() {}
      onerror: (() => void) | null = null;
    }
    vi.stubGlobal("EventSource", MockEventSource);

    let resolveCancelA!: (res: Response) => void;
    let resolveDetailB!: (res: Response) => void;

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/health")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({ ok: true, mode: "local", version: "1.0.0", platform: "Windows", python_version: "3.12.16", codex_found: true }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            ),
          );
        }
        if (url.endsWith("/api/runs")) {
          return Promise.resolve(
            new Response(JSON.stringify({ ok: true, runs: [runARunning, runBFailed] }), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (url.endsWith("/api/runs/run_alpha_1")) {
          return Promise.resolve(
            new Response(JSON.stringify({ ok: true, run: runARunning, report_markdown: "", log_tail: ["A running"] }), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (url.includes("/api/runs/run_alpha_1/cancel")) {
          return new Promise<Response>((res) => {
            resolveCancelA = res;
          });
        }
        if (url.endsWith("/api/runs/run_beta_2")) {
          return new Promise<Response>((res) => {
            resolveDetailB = res;
          });
        }
        return Promise.resolve(new Response("{}", { status: 404, headers: { "Content-Type": "application/json" } }));
      }),
    );

    render(<App />);
    await waitFor(() => expect(screen.getByText("本地控制台已连接")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /本地控制台/ }));

    // Wait for Run A (running) to be selected so the Cancel button renders
    const cancelBtn = await waitFor(() => screen.getByRole("button", { name: /中止运行|Cancel/i }));

    // 1. User requests cancellation of Run A (deferred!)
    fireEvent.click(cancelBtn);

    // 2. User immediately switches to Run B (deferred detail!)
    fireEvent.click(screen.getByRole("button", { name: /run_beta_2/ }));

    // 3. Run B detail resolves with FAIL verdict, B's report & logs
    resolveDetailB(
      new Response(
        JSON.stringify({
          ok: true,
          run: runBFailed,
          report_markdown: "REPORT_FOR_B_FAIL\nP0_COUNT: 1\nP1_COUNT: 2\nGATE_VERDICT: FAIL",
          log_tail: ["LOG_LINE_B"],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    await waitFor(() => expect(screen.getByText(/REPORT_FOR_B_FAIL/)).toBeInTheDocument());
    expect(screen.getByText("GATE_VERDICT: FAIL")).toBeInTheDocument();
    expect(screen.getByText(/LOG_LINE_B/)).toBeInTheDocument();

    // 4. Late cancelRun(A) response arrives showing A completed PASS!
    resolveCancelA(
      new Response(JSON.stringify({ ok: true, run: runACompletedPass }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    await new Promise((r) => setTimeout(r, 30));

    // Selected panel MUST STILL belong 100% to Run B (FAIL + REPORT_FOR_B_FAIL + LOG_LINE_B),
    // while Run A's history button updates to completed/PASS!
    expect(screen.getByText("GATE_VERDICT: FAIL")).toBeInTheDocument();
    expect(screen.queryByText("GATE_VERDICT: PASS")).toBeNull();
    expect(screen.getByText(/REPORT_FOR_B_FAIL/)).toBeInTheDocument();
    expect(screen.getByText(/LOG_LINE_B/)).toBeInTheDocument();
    const histBtnA = screen.getByRole("button", { name: /run_alpha_1/ });
    expect(histBtnA).toHaveTextContent(/completed/i);
    expect(histBtnA).toHaveTextContent(/PASS/);
  });

  it("prevents A->B->A selection race from mixing A's late cancel PASS verdict with B's FAIL report/logs (R11-P1-07)", async () => {
    const runARunning = {
      id: "run_aba_alpha",
      mode: "final_gate",
      workspace: "/ws",
      model: "gpt-6.3-astra",
      effort: "xhigh",
      allow_write: false,
      bundled_files: 3,
      bundled_bytes: 1200,
      screenshots: [],
      status: "running",
      exit_code: null,
      verdict: null,
      p0_count: null,
      p1_count: null,
      error: null,
      created_at: "2026-12-27T00:00:02Z",
      finished_at: null,
    };
    const runACompletedPass = {
      ...runARunning,
      status: "completed",
      exit_code: 0,
      verdict: "PASS",
      p0_count: 0,
      p1_count: 0,
      finished_at: "2026-12-27T00:00:05Z",
    };
    const runBFailed = {
      id: "run_aba_beta",
      mode: "final_gate",
      workspace: "/ws",
      model: "gpt-6.3-astra",
      effort: "xhigh",
      allow_write: false,
      bundled_files: 3,
      bundled_bytes: 1200,
      screenshots: [],
      status: "failed",
      exit_code: 1,
      verdict: "FAIL",
      p0_count: 1,
      p1_count: 0,
      error: "Gate failed",
      created_at: "2026-12-27T00:00:01Z",
      finished_at: "2026-12-27T00:00:03Z",
    };

    class MockEventSource {
      addEventListener() {}
      close() {}
      onerror: (() => void) | null = null;
    }
    vi.stubGlobal("EventSource", MockEventSource);

    let detailACalls = 0;
    let resolveCancelA!: (res: Response) => void;
    let resolveDetailA2!: (res: Response) => void;

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/health")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({ ok: true, mode: "local", version: "1.0.0", platform: "Windows", python_version: "3.12.16", codex_found: true }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            ),
          );
        }
        if (url.endsWith("/api/runs")) {
          return Promise.resolve(
            new Response(JSON.stringify({ ok: true, runs: [runARunning, runBFailed] }), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (url.endsWith("/api/runs/run_aba_alpha")) {
          detailACalls += 1;
          if (detailACalls === 1) {
            return Promise.resolve(
              new Response(JSON.stringify({ ok: true, run: runARunning, report_markdown: "", log_tail: ["LOG_A_INITIAL"] }), {
                status: 200,
                headers: { "Content-Type": "application/json" },
              }),
            );
          }
          return new Promise<Response>((res) => {
            resolveDetailA2 = res;
          });
        }
        if (url.includes("/api/runs/run_aba_alpha/cancel")) {
          return new Promise<Response>((res) => {
            resolveCancelA = res;
          });
        }
        if (url.endsWith("/api/runs/run_aba_beta")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                ok: true,
                run: runBFailed,
                report_markdown: "REPORT_ONLY_FOR_BETA_FAIL\nP0_COUNT: 1\nP1_COUNT: 0\nGATE_VERDICT: FAIL",
                log_tail: ["LOG_ONLY_FOR_BETA"],
              }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            ),
          );
        }
        return Promise.resolve(new Response("{}", { status: 404, headers: { "Content-Type": "application/json" } }));
      }),
    );

    render(<App />);
    await waitFor(() => expect(screen.getByText("本地控制台已连接")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /本地控制台/ }));

    // 1. Request cancellation of Run A (deferred)
    const cancelBtn = await waitFor(() => screen.getByRole("button", { name: /中止运行|Cancel/i }));
    fireEvent.click(cancelBtn);

    // 2. Select Run B and receive its FAIL report + logs
    fireEvent.click(screen.getByRole("button", { name: /run_aba_beta/ }));
    await waitFor(() => expect(screen.getByText(/REPORT_ONLY_FOR_BETA_FAIL/)).toBeInTheDocument());
    expect(screen.getByText(/LOG_ONLY_FOR_BETA/)).toBeInTheDocument();

    // 3. Return to Run A while getRunDetail(A) #2 is still pending
    fireEvent.click(screen.getByRole("button", { name: /run_aba_alpha/ }));

    // 4. Earlier cancelRun(A) response arrives with PASS before detail #2 resolves!
    resolveCancelA(
      new Response(JSON.stringify({ ok: true, run: runACompletedPass }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    await new Promise((r) => setTimeout(r, 30));

    // MUST NEVER show Run A's PASS verdict alongside Run B's report or logs!
    expect(screen.queryByText(/REPORT_ONLY_FOR_BETA_FAIL/)).toBeNull();
    expect(screen.queryByText(/LOG_ONLY_FOR_BETA/)).toBeNull();

    // 5. Authoritative detail #2 for Run A arrives -> now displays A's PASS alongside A's own report & logs!
    resolveDetailA2(
      new Response(
        JSON.stringify({
          ok: true,
          run: runACompletedPass,
          report_markdown: "REPORT_FOR_ALPHA_PASS\nP0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS",
          log_tail: ["LOG_FOR_ALPHA_DONE"],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    await waitFor(() => expect(screen.getByText(/REPORT_FOR_ALPHA_PASS/)).toBeInTheDocument());
    expect(screen.getByText("GATE_VERDICT: PASS")).toBeInTheDocument();
    expect(screen.getByText(/LOG_FOR_ALPHA_DONE/)).toBeInTheDocument();
  });

  it("supports dual-view swimlane atlas switching between Hub Coordination and Three-Party Workflow with 3-round stop-loss", async () => {
    mockStaticMode();
    render(<App />);
    await waitFor(() => expect(screen.getByText("GitHub Pages 预览模式")).toBeInTheDocument());

    // Default view: Hub Coordination Workflow (14 nodes N01..N14)
    expect(screen.getByTestId("atlas-view-hub")).toBeInTheDocument();
    expect(screen.getByTestId("atlas-view-three-party")).toBeInTheDocument();
    expect(screen.getAllByTestId(/^workflow-node-N\d{2}$/)).toHaveLength(14);

    // Switch to View 2: Claude Code · Codex · Gemini Three-Party Workflow (18 nodes T01..T18)
    fireEvent.click(screen.getByTestId("atlas-view-three-party"));
    expect(screen.getAllByTestId(/^workflow-node-T\d{2}$/)).toHaveLength(18);

    // Inspect Codex Final Gate node T13 -> displays model & 3-round stop-loss rule
    fireEvent.click(screen.getByTestId("workflow-node-T13"));
    const insp = screen.getByTestId("node-inspector");
    expect(insp).toHaveTextContent("gpt-6.2-astra");
    expect(insp).toHaveTextContent(/3\s*轮|Round 3/i);

    // Open Model & Redlines modal via View 2's Full Model Matrix button -> shows Three-Party Matrix & R6 stop-loss
    fireEvent.click(screen.getByRole("button", { name: /完整模型总表/ }));
    const modal = screen.getByTestId("model-redlines-modal");
    expect(modal).toHaveTextContent("R6");
    expect(modal).toHaveTextContent("Opus 5.5");
    expect(modal).toHaveTextContent("gemini-4-neon-high");
  });
});
