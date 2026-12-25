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
});
