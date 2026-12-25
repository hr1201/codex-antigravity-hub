import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Copy,
  FileSearch,
  FolderSearch,
  Play,
  ShieldCheck,
  Square,
  Terminal,
} from "lucide-react";
import type { Locale } from "../data/workflowData";
import { t } from "../data/i18n";
import {
  cancelRun,
  getRunDetail,
  HubApiError,
  launchRun,
  listRuns,
  previewBundle,
  runSecretScan,
  subscribeRunEvents,
  type BundlePreviewResult,
  type HubRunRecord,
  type LocalHealth,
  type SecretScanResult,
} from "../utils/apiClient";

const LOCAL_START_CMD = [
  "git clone https://github.com/hr1201/codex-antigravity-hub.git",
  "cd codex-antigravity-hub",
  "npm --prefix web install && npm --prefix web run build",
  "python server/hub.py --open",
].join("\n");

interface LocalConsoleViewProps {
  locale: Locale;
  health: LocalHealth;
}

export function LocalConsoleView({ locale, health }: LocalConsoleViewProps) {
  const [copiedCmd, setCopiedCmd] = useState(false);

  // Local console state
  const [workspace, setWorkspace] = useState(".");
  const [mode, setMode] = useState<"blind_review" | "track_dev" | "final_gate">("final_gate");
  const [model, setModel] = useState("gpt-6.3-astra");
  const [effort, setEffort] = useState("xhigh");
  const [allowWrite, setAllowWrite] = useState(false);
  const [bundleGlobs, setBundleGlobs] = useState("server/**/*.py, web/src/**/*.ts, web/src/**/*.tsx");
  const [screenshots, setScreenshots] = useState("");
  const [prompt, setPrompt] = useState(
    "Perform a strict read-only audit for P0/P1 defects. End with:\nP0_COUNT: <int>\nP1_COUNT: <int>\nGATE_VERDICT: PASS|FAIL",
  );

  const [bundlePreview, setBundlePreview] = useState<BundlePreviewResult | null>(null);
  const [scanPatterns, setScanPatterns] = useState("");
  const [scanResult, setScanResult] = useState<SecretScanResult | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [runs, setRuns] = useState<HubRunRecord[]>([]);
  const [selectedRun, setSelectedRun] = useState<HubRunRecord | null>(null);
  const [logs, setLogs] = useState<string[]>([]);
  const [reportMd, setReportMd] = useState("");
  const unsubRef = useRef<(() => void) | null>(null);
  const activeRunIdRef = useRef<string | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    if (!health.connected) return;
    listRuns().then((items) => {
      if (!mountedRef.current) return;
      setRuns(items);
      if (items.length > 0 && !activeRunIdRef.current) {
        void selectRun(items[0].id);
      }
    });
    return () => {
      mountedRef.current = false;
      unsubRef.current?.();
      unsubRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [health.connected]);

  const selectRun = async (runId: string) => {
    unsubRef.current?.();
    unsubRef.current = null;
    activeRunIdRef.current = runId;
    try {
      const detail = await getRunDetail(runId);
      if (!mountedRef.current || activeRunIdRef.current !== runId) return;
      setSelectedRun(detail.run);
      setReportMd(detail.report_markdown);
      if (detail.run.status === "running") {
        // SSE stream replays the full backlog; start empty so log lines are never duplicated.
        setLogs([]);
        unsubRef.current = subscribeRunEvents(runId, {
          onLog: (line) => {
            if (activeRunIdRef.current === runId) setLogs((prev) => [...prev.slice(-800), line]);
          },
          onStatus: (r) => {
            setRuns((prev) => [r, ...prev.filter((x) => x.id !== r.id)]);
            if (activeRunIdRef.current === runId) setSelectedRun(r);
          },
          onDone: async (r) => {
            setRuns((prev) => [r, ...prev.filter((x) => x.id !== r.id)]);
            if (activeRunIdRef.current !== runId) return;
            setSelectedRun(r);
            try {
              const finalDetail = await getRunDetail(r.id);
              if (mountedRef.current && activeRunIdRef.current === runId) {
                setReportMd(finalDetail.report_markdown);
              }
            } catch {
              // ignore
            }
          },
        });
      } else {
        setLogs(detail.log_tail);
      }
    } catch (err) {
      if (mountedRef.current) setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  if (!health.connected) {
    return (
      <section className="mx-auto max-w-4xl space-y-5">
        <div className="rounded-2xl border border-indigo-200 bg-gradient-to-br from-white via-indigo-50/40 to-emerald-50/40 p-6 shadow-xs">
          <div className="flex items-start gap-3">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-indigo-600 text-white">
              <Terminal className="h-5 w-5" />
            </div>
            <div className="min-w-0 flex-1">
              <h2 className="text-base font-bold text-slate-900">{t(locale, "console.staticTitle")}</h2>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{t(locale, "console.staticDesc")}</p>
            </div>
          </div>

          <div className="mt-4 overflow-hidden rounded-xl border border-slate-800 bg-slate-950">
            <div className="flex items-center justify-between border-b border-slate-800 px-4 py-2 text-xs text-slate-400">
              <span>Zero-dependency Local Companion Quickstart</span>
              <button
                type="button"
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(LOCAL_START_CMD);
                    setCopiedCmd(true);
                    window.setTimeout(() => setCopiedCmd(false), 1800);
                  } catch {
                    // ignore
                  }
                }}
                className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-1 text-slate-100 hover:bg-slate-700"
              >
                {copiedCmd ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                {copiedCmd ? t(locale, "btn.copied") : t(locale, "btn.copy")}
              </button>
            </div>
            <pre className="overflow-x-auto p-4 text-xs leading-relaxed text-emerald-300">
              <code>{LOCAL_START_CMD}</code>
            </pre>
          </div>

          <p className="mt-3 text-xs text-slate-500">{t(locale, "console.staticNote")}</p>

          <div className="mt-4 grid gap-3 sm:grid-cols-3">
            {[
              { title: "127.0.0.1 + CSRF Guard", desc: "X-Hub-Client + same-origin check on every POST" },
              { title: "Zero pip install", desc: "100% Python 3.10+ stdlib HTTP + SSE server" },
              { title: "Fail-Closed Final Gate", desc: "413 on bundle overflow · INVALID on missing verdict" },
            ].map((card) => (
              <div key={card.title} className="rounded-xl border border-slate-200 bg-white/90 p-3.5">
                <div className="text-xs font-bold text-slate-900">{card.title}</div>
                <div className="mt-1 text-[11px] text-slate-600">{card.desc}</div>
              </div>
            ))}
          </div>
        </div>
      </section>
    );
  }

  const handlePreviewBundle = async () => {
    setErrorMsg(null);
    try {
      const globs = bundleGlobs
        .split(/[\r\n,]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await previewBundle({ workspace, include_globs: globs });
      setBundlePreview(res);
    } catch (err) {
      setErrorMsg(err instanceof HubApiError ? `${err.code}: ${err.message}` : String(err));
    }
  };

  const handleLaunchRun = async () => {
    setErrorMsg(null);
    try {
      const globs = bundleGlobs
        .split(/[\r\n,]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      const shots = screenshots
        .split(/[\r\n,]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await launchRun({
        mode,
        workspace,
        model,
        effort,
        prompt,
        allow_write: mode === "track_dev" && allowWrite,
        include_globs: mode === "track_dev" ? [] : globs,
        screenshot_paths: shots,
      });
      setRuns((prev) => [res.run, ...prev]);
      await selectRun(res.run.id);
    } catch (err) {
      setErrorMsg(err instanceof HubApiError ? `${err.code}: ${err.message}` : String(err));
    }
  };

  const handleSecretScan = async () => {
    setErrorMsg(null);
    try {
      const custom = scanPatterns
        .split(/\r?\n/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await runSecretScan({ workspace, custom_patterns: custom });
      setScanResult(res);
    } catch (err) {
      setErrorMsg(err instanceof HubApiError ? `${err.code}: ${err.message}` : String(err));
    }
  };

  return (
    <section className="space-y-5">
      {/* Connected runtime bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-emerald-200 bg-emerald-50/70 px-5 py-3 text-xs">
        <div className="flex flex-wrap items-center gap-3 text-emerald-900">
          <span className="inline-flex items-center gap-1.5 font-bold">
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            {t(locale, "mode.local")}
          </span>
          <span className="font-mono text-emerald-800">
            Python {health.python_version} · {health.platform}
          </span>
          <span className="font-mono text-emerald-800">
            Codex: {health.codex_found ? health.codex_version || "ready" : "missing"}
          </span>
        </div>
        {!health.codex_found && <span className="font-semibold text-amber-800">{t(locale, "console.codexMissing")}</span>}
      </div>

      {errorMsg && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-12">
        {/* Left: Run launcher + Secret scanner */}
        <div className="space-y-5 lg:col-span-5">
          <div className="space-y-3.5 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
            <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <Play className="h-4 w-4 text-indigo-600" />
              {t(locale, "console.launchTitle")}
            </h3>

            <div>
              <label className="block text-xs font-semibold text-slate-700">{t(locale, "studio.workspace")}</label>
              <input
                type="text"
                value={workspace}
                onChange={(e) => setWorkspace(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
              />
            </div>

            <div className="grid gap-3 sm:grid-cols-3">
              <div className="sm:col-span-3">
                <label className="block text-xs font-semibold text-slate-700">{t(locale, "console.mode")}</label>
                <select
                  value={mode}
                  onChange={(e) => {
                    const next = e.target.value as "blind_review" | "track_dev" | "final_gate";
                    setMode(next);
                    setEffort(next === "final_gate" ? "xhigh" : "high");
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                >
                  <option value="final_gate">{t(locale, "console.modeGate")}</option>
                  <option value="blind_review">{t(locale, "console.modeBlind")}</option>
                  <option value="track_dev">{t(locale, "console.modeDev")}</option>
                </select>
              </div>
              <div className="sm:col-span-2">
                <label className="block text-xs font-semibold text-slate-700">{t(locale, "studio.model")}</label>
                <input
                  type="text"
                  value={model}
                  onChange={(e) => setModel(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 font-mono text-xs"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700">Effort</label>
                <select
                  value={effort}
                  onChange={(e) => setEffort(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                >
                  <option value="medium">medium</option>
                  <option value="high">high</option>
                  <option value="xhigh">xhigh</option>
                </select>
              </div>
            </div>

            {mode === "track_dev" && (
              <label className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                <input
                  type="checkbox"
                  checked={allowWrite}
                  onChange={(e) => setAllowWrite(e.target.checked)}
                />
                {t(locale, "console.allowWrite")}
              </label>
            )}

            {mode !== "track_dev" && (
              <div>
                <div className="flex items-center justify-between">
                  <label className="text-xs font-semibold text-slate-700">{t(locale, "studio.bundleGlobs")}</label>
                  <button
                    type="button"
                    onClick={handlePreviewBundle}
                    className="inline-flex items-center gap-1 text-[11px] font-semibold text-indigo-600 hover:underline"
                  >
                    <FolderSearch className="h-3.5 w-3.5" />
                    {t(locale, "console.previewBundle")}
                  </button>
                </div>
                <input
                  type="text"
                  value={bundleGlobs}
                  onChange={(e) => setBundleGlobs(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 font-mono text-xs"
                />
                {bundlePreview && (
                  <div className="mt-1.5 text-[11px] font-mono text-slate-600">
                    {bundlePreview.file_count} files · {(bundlePreview.total_bytes / 1024).toFixed(1)} KiB
                    {bundlePreview.truncated ? " (EXCEEDS CAP — narrow globs!)" : " (OK)"}
                  </div>
                )}
              </div>
            )}

            <div>
              <label className="block text-xs font-semibold text-slate-700">{t(locale, "studio.screenshots")}</label>
              <input
                type="text"
                value={screenshots}
                onChange={(e) => setScreenshots(e.target.value)}
                placeholder="docs/images/workflow-atlas.png"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 font-mono text-xs"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700">{t(locale, "console.prompt")}</label>
              <textarea
                rows={4}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
              />
            </div>

            <button
              type="button"
              onClick={handleLaunchRun}
              className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-bold text-white shadow-xs transition hover:bg-indigo-700"
            >
              <Play className="h-4 w-4" />
              {t(locale, "console.launchBtn")}
            </button>
          </div>

          {/* Zero-Leak Secret Scanner */}
          <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
            <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <ShieldCheck className="h-4 w-4 text-emerald-600" />
              {t(locale, "console.scanTitle")}
            </h3>
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t(locale, "console.customRegex")}</label>
              <textarea
                rows={2}
                value={scanPatterns}
                onChange={(e) => setScanPatterns(e.target.value)}
                placeholder="internal\.corp\.local"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 font-mono text-xs"
              />
            </div>
            <button
              type="button"
              onClick={handleSecretScan}
              className="inline-flex w-full items-center justify-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-bold text-emerald-800 hover:bg-emerald-100"
            >
              <FileSearch className="h-4 w-4" />
              {t(locale, "console.scanBtn")}
            </button>
            {scanResult && (
              <div
                className={`rounded-xl border p-3 text-xs ${
                  scanResult.hit_count === 0
                    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                    : "border-rose-200 bg-rose-50 text-rose-800"
                }`}
              >
                <div className="font-bold">
                  Scanned {scanResult.scanned_files} files · {scanResult.hit_count} hits
                </div>
                {scanResult.hits.length > 0 && (
                  <ul className="mt-2 space-y-1 font-mono text-[11px]">
                    {scanResult.hits.slice(0, 10).map((h, i) => (
                      <li key={`${h.file}-${h.line}-${i}`}>
                        [{h.rule}] {h.file}:{h.line}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Right: Run history, SSE log stream & Markdown report */}
        <div className="flex flex-col space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs lg:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-bold text-slate-900">{t(locale, "console.runsTitle")}</h3>
            {selectedRun?.status === "running" && (
              <button
                type="button"
                onClick={async () => {
                  try {
                    const res = await cancelRun(selectedRun.id);
                    setSelectedRun(res.run);
                  } catch (err) {
                    setErrorMsg(err instanceof Error ? err.message : String(err));
                  }
                }}
                className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-3 py-1 text-xs font-semibold text-white hover:bg-rose-700"
              >
                <Square className="h-3 w-3" />
                {t(locale, "console.cancelBtn")}
              </button>
            )}
          </div>

          {runs.length === 0 ? (
            <div className="flex flex-1 items-center justify-center rounded-xl border border-dashed border-slate-200 p-10 text-center text-xs text-slate-500">
              {t(locale, "console.noRuns")}
            </div>
          ) : (
            <>
              <div className="flex flex-wrap gap-2">
                {runs.slice(0, 8).map((r) => (
                  <button
                    key={r.id}
                    type="button"
                    onClick={() => selectRun(r.id)}
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 font-mono text-[11px] font-semibold ${
                      selectedRun?.id === r.id
                        ? "border-indigo-500 bg-indigo-50 text-indigo-800"
                        : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-white"
                    }`}
                  >
                    <span>{r.id}</span>
                    <span className="text-[10px] uppercase text-slate-500">{r.status}</span>
                    {r.verdict && (
                      <span
                        className={`rounded px-1 text-[10px] font-bold ${
                          r.verdict === "PASS" ? "bg-emerald-600 text-white" : "bg-rose-600 text-white"
                        }`}
                      >
                        {r.verdict}
                      </span>
                    )}
                  </button>
                ))}
              </div>

              {selectedRun && (
                <div className="flex flex-wrap items-center gap-2 rounded-xl bg-slate-50 px-3.5 py-2 font-mono text-xs text-slate-700">
                  <span>{selectedRun.mode}</span>
                  <span>·</span>
                  <span>
                    {selectedRun.model} ({selectedRun.effort})
                  </span>
                  {selectedRun.p0_count !== null && <span>· P0={selectedRun.p0_count}</span>}
                  {selectedRun.p1_count !== null && <span>· P1={selectedRun.p1_count}</span>}
                  {selectedRun.verdict && (
                    <span
                      className={`ml-auto rounded px-2 py-0.5 font-bold ${
                        selectedRun.verdict === "PASS" ? "bg-emerald-600 text-white" : "bg-rose-600 text-white"
                      }`}
                    >
                      GATE_VERDICT: {selectedRun.verdict}
                    </span>
                  )}
                </div>
              )}

              <pre className="custom-scroll h-56 overflow-auto rounded-xl bg-slate-950 p-4 text-[11px] leading-relaxed text-emerald-300">
                <code>{logs.length > 0 ? logs.join("\n") : "(waiting for output...)"}</code>
              </pre>

              {reportMd && (
                <div>
                  <h4 className="mb-1.5 text-xs font-bold text-slate-800">{t(locale, "console.reportTitle")}</h4>
                  <pre className="custom-scroll max-h-60 overflow-auto rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs leading-relaxed text-slate-800">
                    <code>{reportMd}</code>
                  </pre>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </section>
  );
}
