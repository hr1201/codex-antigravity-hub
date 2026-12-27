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

const DEFAULT_MODE_PROMPTS: Record<"blind_review" | "track_dev" | "final_gate", string> = {
  final_gate:
    "Perform a strict read-only Final Gate audit for P0/P1 defects. End with:\nP0_COUNT: <int>\nP1_COUNT: <int>\nGATE_VERDICT: PASS|FAIL",
  blind_review:
    "Perform an advisory read-only design/code blind review (non-gating). List architectural risks, edge cases, and recommended fixes.",
  track_dev:
    "Implement Track A changes strictly inside your assigned file globs. Run typecheck, unit tests, and build, and report verification outputs.",
};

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
  const [prompt, setPrompt] = useState(DEFAULT_MODE_PROMPTS.final_gate);

  const [bundlePreview, setBundlePreview] = useState<{ workspace: string; globs: string; result: BundlePreviewResult } | null>(null);
  const [scanPatterns, setScanPatterns] = useState("");
  const [scanResult, setScanResult] = useState<{ workspace: string; patterns: string; result: SecretScanResult } | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [runs, setRuns] = useState<HubRunRecord[]>([]);
  const [viewState, setViewState] = useState<{
    runId: string;
    run: HubRunRecord;
    logs: string[];
    reportMd: string;
  } | null>(null);
  const selectedRun = viewState?.run ?? null;
  const logs = viewState?.logs ?? [];
  const reportMd = viewState?.reportMd ?? "";
  const unsubRef = useRef<(() => void) | null>(null);
  const pollTimerRef = useRef<number | null>(null);
  const activeRunIdRef = useRef<string | null>(null);
  const selectionGenRef = useRef(0);
  const listReqIdRef = useRef(0);
  const scanReqIdRef = useRef(0);
  const bundleReqIdRef = useRef(0);
  const mountedRef = useRef(true);

  const mergeRunRecord = (existing: HubRunRecord | undefined, incoming: HubRunRecord): HubRunRecord => {
    if (!existing) return incoming;
    // R11-P1-07: Prevent stale running snapshots from regressing an already-known terminal state!
    if (existing.status !== "running" && incoming.status === "running") {
      return existing;
    }
    return incoming;
  };

  const clearPollTimer = () => {
    if (pollTimerRef.current !== null) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  };

  useEffect(() => {
    mountedRef.current = true;
    if (!health.connected) return;
    const reqId = ++listReqIdRef.current;
    listRuns().then((items) => {
      if (!mountedRef.current || listReqIdRef.current !== reqId) return;
      // R10-P1-07: Merge safely without overwriting newer locally launched runs or terminal statuses!
      setRuns((prev) => {
        if (prev.length === 0) return items;
        const byId = new Map(prev.map((r) => [r.id, r]));
        const merged = items.map((item) => mergeRunRecord(byId.get(item.id), item));
        for (const r of prev) {
          if (!items.some((item) => item.id === r.id)) {
            merged.unshift(r);
          }
        }
        return merged;
      });
      if (items.length > 0 && !activeRunIdRef.current) {
        void selectRun(items[0].id);
      }
    });
    return () => {
      mountedRef.current = false;
      listReqIdRef.current += 1;
      clearPollTimer();
      unsubRef.current?.();
      unsubRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [health.connected]);

  const upsertRun = (prev: HubRunRecord[], next: HubRunRecord): HubRunRecord[] =>
    prev.some((x) => x.id === next.id)
      ? prev.map((x) => (x.id === next.id ? mergeRunRecord(x, next) : x))
      : [next, ...prev];

  const reconcileRun = async (runId: string, gen: number) => {
    if (!mountedRef.current || activeRunIdRef.current !== runId || selectionGenRef.current !== gen) return;
    try {
      const detail = await getRunDetail(runId);
      if (!mountedRef.current || activeRunIdRef.current !== runId || selectionGenRef.current !== gen) return;
      setErrorMsg(null);
      setRuns((prev) => upsertRun(prev, detail.run));
      setViewState((prev) => ({
        runId,
        run: mergeRunRecord(prev?.runId === runId ? prev.run : undefined, detail.run),
        logs: detail.log_tail,
        reportMd: detail.report_markdown,
      }));
      if (detail.run.status === "running") {
        clearPollTimer();
        pollTimerRef.current = window.setTimeout(() => {
          void reconcileRun(runId, gen);
        }, 1500);
      }
    } catch {
      if (mountedRef.current && activeRunIdRef.current === runId && selectionGenRef.current === gen) {
        clearPollTimer();
        pollTimerRef.current = window.setTimeout(() => {
          void reconcileRun(runId, gen);
        }, 2500);
      }
    }
  };

  const selectRun = async (runId: string) => {
    const gen = ++selectionGenRef.current;
    clearPollTimer();
    unsubRef.current?.();
    unsubRef.current = null;
    activeRunIdRef.current = runId;
    // R11-P1-07: Immediately clear evidence belonging to any previously selected run so verdicts & logs can NEVER mix!
    setViewState((prev) => (prev && prev.runId === runId ? prev : null));
    try {
      const detail = await getRunDetail(runId);
      if (!mountedRef.current || activeRunIdRef.current !== runId || selectionGenRef.current !== gen) return;
      setErrorMsg(null);
      // R9-P1-08: Synchronize BOTH `runs` history AND atomic `viewState` on every authoritative response!
      setRuns((prev) => upsertRun(prev, detail.run));
      setViewState((prev) => ({
        runId,
        run: mergeRunRecord(prev?.runId === runId ? prev.run : undefined, detail.run),
        // SSE stream replays the full backlog; start empty when running so log lines are never duplicated.
        logs: detail.run.status === "running" ? [] : detail.log_tail,
        reportMd: detail.report_markdown,
      }));
      if (detail.run.status === "running") {
        unsubRef.current = subscribeRunEvents(runId, {
          onLog: (line) => {
            if (activeRunIdRef.current === runId && selectionGenRef.current === gen) {
              setViewState((prev) =>
                prev && prev.runId === runId
                  ? { ...prev, logs: [...prev.logs.slice(-800), line] }
                  : prev,
              );
            }
          },
          onStatus: (r) => {
            setRuns((prev) => upsertRun(prev, r));
            if (activeRunIdRef.current === runId && selectionGenRef.current === gen) {
              setViewState((prev) =>
                prev && prev.runId === runId ? { ...prev, run: mergeRunRecord(prev.run, r) } : prev,
              );
            }
          },
          onDone: async (r) => {
            clearPollTimer();
            setRuns((prev) => upsertRun(prev, r));
            if (activeRunIdRef.current !== runId || selectionGenRef.current !== gen) return;
            setViewState((prev) =>
              prev && prev.runId === runId ? { ...prev, run: mergeRunRecord(prev.run, r) } : prev,
            );
            try {
              const finalDetail = await getRunDetail(r.id);
              if (mountedRef.current && activeRunIdRef.current === runId && selectionGenRef.current === gen) {
                setRuns((prev) => upsertRun(prev, finalDetail.run));
                setViewState((prev) => ({
                  runId,
                  run: mergeRunRecord(prev?.runId === runId ? prev.run : undefined, finalDetail.run),
                  logs: prev && prev.runId === runId && prev.logs.length > 0 ? prev.logs : finalDetail.log_tail,
                  reportMd: finalDetail.report_markdown,
                }));
              }
            } catch {
              // ignore
            }
          },
          onError: () => {
            // R8-P1-11: Reconcile authoritative persisted run status on SSE interruption instead of stranding UI!
            void reconcileRun(runId, gen);
          },
        });
      }
    } catch (err) {
      if (mountedRef.current && activeRunIdRef.current === runId && selectionGenRef.current === gen) {
        setErrorMsg(err instanceof Error ? err.message : String(err));
        // R9-P1-08: Schedule reconciliation retry on initial detail-fetch failure!
        clearPollTimer();
        pollTimerRef.current = window.setTimeout(() => {
          void reconcileRun(runId, gen);
        }, 2500);
      }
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
    const reqId = ++bundleReqIdRef.current;
    const reqWorkspace = workspace;
    const reqGlobs = bundleGlobs;
    setErrorMsg(null);
    setBundlePreview(null);
    try {
      const globs = reqGlobs
        .split(/[\r\n,]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await previewBundle({ workspace: reqWorkspace, include_globs: globs });
      if (!mountedRef.current || bundleReqIdRef.current !== reqId) return;
      setBundlePreview({ workspace: reqWorkspace, globs: reqGlobs, result: res });
    } catch (err) {
      if (!mountedRef.current || bundleReqIdRef.current !== reqId) return;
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
      if (!mountedRef.current) return;
      listReqIdRef.current += 1;
      setRuns((prev) => upsertRun(prev, res.run));
      await selectRun(res.run.id);
    } catch (err) {
      if (!mountedRef.current) return;
      setErrorMsg(err instanceof HubApiError ? `${err.code}: ${err.message}` : String(err));
    }
  };

  const handleSecretScan = async () => {
    const reqId = ++scanReqIdRef.current;
    const reqWorkspace = workspace;
    const reqPatterns = scanPatterns;
    setErrorMsg(null);
    setScanResult(null);
    try {
      const custom = reqPatterns
        .split(/\r?\n/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await runSecretScan({ workspace: reqWorkspace, custom_patterns: custom });
      if (!mountedRef.current || scanReqIdRef.current !== reqId) return;
      setScanResult({ workspace: reqWorkspace, patterns: reqPatterns, result: res });
    } catch (err) {
      if (!mountedRef.current || scanReqIdRef.current !== reqId) return;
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
                onChange={(e) => {
                  setWorkspace(e.target.value);
                  scanReqIdRef.current += 1;
                  bundleReqIdRef.current += 1;
                  setScanResult(null);
                  setBundlePreview(null);
                }}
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
                    setPrompt((prev) =>
                      Object.values(DEFAULT_MODE_PROMPTS).includes(prev) ? DEFAULT_MODE_PROMPTS[next] : prev,
                    );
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
                  onChange={(e) => {
                    setBundleGlobs(e.target.value);
                    bundleReqIdRef.current += 1;
                    setBundlePreview(null);
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 font-mono text-xs"
                />
                {bundlePreview && bundlePreview.workspace === workspace && bundlePreview.globs === bundleGlobs && (
                  <div className="mt-1.5 text-[11px] font-mono text-slate-600">
                    {bundlePreview.result.file_count} files · {(bundlePreview.result.total_bytes / 1024).toFixed(1)} KiB
                    {bundlePreview.result.truncated ? " (EXCEEDS CAP — narrow globs!)" : " (OK)"}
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
                onChange={(e) => {
                  setScanPatterns(e.target.value);
                  scanReqIdRef.current += 1;
                  setScanResult(null);
                }}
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
            {scanResult && scanResult.workspace === workspace && scanResult.patterns === scanPatterns && (() => {
              const res = scanResult.result;
              const isIncomplete =
                res.complete === false || (res.unreadable_count ?? 0) > 0 || res.truncated;
              const toneClass =
                res.hit_count > 0
                  ? "border-rose-200 bg-rose-50 text-rose-800"
                  : isIncomplete
                    ? "border-amber-200 bg-amber-50 text-amber-900"
                    : "border-emerald-200 bg-emerald-50 text-emerald-800";
              return (
                <div data-testid="secret-scan-result" className={`rounded-xl border p-3 text-xs ${toneClass}`}>
                  <div className="font-bold">
                    Scanned {res.scanned_files} files · {res.hit_count} hits
                    {isIncomplete
                      ? ` · Incomplete (${res.unreadable_count ?? 0} unreadable${res.truncated ? ", truncated" : ""})`
                      : ""}
                  </div>
                  {isIncomplete && res.unreadable_paths && res.unreadable_paths.length > 0 && (
                    <ul className="mt-1.5 space-y-0.5 font-mono text-[11px]">
                      {res.unreadable_paths.slice(0, 5).map((p, i) => (
                        <li key={`${p}-${i}`}>[unreadable] {p}</li>
                      ))}
                    </ul>
                  )}
                  {res.hits.length > 0 && (
                    <ul className="mt-2 space-y-1 font-mono text-[11px]">
                      {res.hits.slice(0, 10).map((h, i) => (
                        <li key={`${h.file}-${h.line}-${i}`}>
                          [{h.rule}] {h.file}:{h.line}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              );
            })()}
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
                  const targetId = selectedRun.id;
                  const cancelGen = selectionGenRef.current;
                  try {
                    const res = await cancelRun(targetId);
                    if (!mountedRef.current) return;
                    // R10-P1-07 & R11-P1-07: Refresh history unconditionally (non-regressing),
                    // but update displayed viewState ONLY if BOTH runId AND selection generation still match!
                    setRuns((prev) => upsertRun(prev, res.run));
                    if (activeRunIdRef.current === targetId && selectionGenRef.current === cancelGen) {
                      setViewState((prev) =>
                        prev && prev.runId === targetId
                          ? { ...prev, run: mergeRunRecord(prev.run, res.run) }
                          : prev,
                      );
                    }
                  } catch (err) {
                    if (!mountedRef.current) return;
                    if (activeRunIdRef.current === targetId && selectionGenRef.current === cancelGen) {
                      setErrorMsg(err instanceof Error ? err.message : String(err));
                    }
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
                    {r.mode === "final_gate" && r.verdict ? (
                      <span
                        className={`rounded px-1 text-[10px] font-bold ${
                          r.verdict === "PASS" ? "bg-emerald-600 text-white" : "bg-rose-600 text-white"
                        }`}
                      >
                        {r.verdict}
                      </span>
                    ) : r.status === "completed" && r.mode !== "final_gate" ? (
                      <span className="rounded bg-slate-200 px-1 text-[10px] font-semibold text-slate-700">
                        {r.mode === "blind_review" ? "ADVISORY" : "DEV"}
                      </span>
                    ) : null}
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
                  {selectedRun.mode === "final_gate" && selectedRun.p0_count !== null && <span>· P0={selectedRun.p0_count}</span>}
                  {selectedRun.mode === "final_gate" && selectedRun.p1_count !== null && <span>· P1={selectedRun.p1_count}</span>}
                  {selectedRun.mode === "final_gate" && selectedRun.verdict ? (
                    <span
                      className={`ml-auto rounded px-2 py-0.5 font-bold ${
                        selectedRun.verdict === "PASS" ? "bg-emerald-600 text-white" : "bg-rose-600 text-white"
                      }`}
                    >
                      GATE_VERDICT: {selectedRun.verdict}
                    </span>
                  ) : selectedRun.status === "completed" && selectedRun.mode !== "final_gate" ? (
                    <span className="ml-auto rounded bg-slate-200 px-2 py-0.5 font-semibold text-slate-700">
                      {selectedRun.mode === "blind_review" ? "Advisory review (non-gating)" : "Dev run (non-gating)"}
                    </span>
                  ) : null}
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
