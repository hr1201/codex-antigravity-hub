import { useMemo, useState } from "react";
import { Check, Copy, Download, Sparkles } from "lucide-react";
import type { Locale } from "../data/workflowData";
import { t } from "../data/i18n";
import {
  DEFAULT_GENERATOR_CONFIG,
  generateBashScript,
  generateHubKickoff,
  generatePowerShellScript,
  generateSkillMarkdown,
  prepareDownloadContent,
  type GeneratorConfig,
} from "../utils/scriptGenerator";

type OutputTab = "kickoff" | "psDev" | "psGate" | "bash" | "skill";

export function PromptStudio({ locale }: { locale: Locale }) {
  const [cfg, setCfg] = useState<GeneratorConfig>(DEFAULT_GENERATOR_CONFIG);
  const [outTab, setOutTab] = useState<OutputTab>("kickoff");
  const [copied, setCopied] = useState(false);

  const output = useMemo(() => {
    if (outTab === "kickoff") return generateHubKickoff(cfg, locale);
    if (outTab === "psDev") return generatePowerShellScript(cfg, "track_dev");
    if (outTab === "psGate") return generatePowerShellScript(cfg, "final_gate");
    if (outTab === "bash") return generateBashScript(cfg, "final_gate");
    return generateSkillMarkdown(cfg);
  }, [cfg, locale, outTab]);

  const downloadFilename =
    outTab === "kickoff"
      ? `${cfg.projectName}-kickoff.txt`
      : outTab === "psDev"
        ? `dispatch-track-a.ps1`
        : outTab === "psGate"
          ? `run-final-gate.ps1`
          : outTab === "bash"
            ? `run-final-gate.sh`
            : `SKILL.md`;

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(output);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  const handleDownload = () => {
    const content = prepareDownloadContent(output, downloadFilename);
    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = downloadFilename;
    a.click();
    URL.revokeObjectURL(url);
  };

  const tabs: Array<{ id: OutputTab; label: string }> = [
    { id: "kickoff", label: t(locale, "studio.tabKickoff") },
    { id: "psDev", label: t(locale, "studio.tabPsDev") },
    { id: "psGate", label: t(locale, "studio.tabPsGate") },
    { id: "bash", label: t(locale, "studio.tabBash") },
    { id: "skill", label: t(locale, "studio.tabSkill") },
  ];

  return (
    <section className="space-y-5">
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="flex items-center gap-2 text-indigo-700">
          <Sparkles className="h-5 w-5" />
          <h2 className="text-base font-bold text-slate-900">{t(locale, "studio.title")}</h2>
        </div>
        <p className="mt-1 text-xs text-slate-600">{t(locale, "studio.subtitle")}</p>
      </div>

      <div className="grid gap-5 lg:grid-cols-12">
        {/* Form Inputs */}
        <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs lg:col-span-5">
          <div>
            <label htmlFor="studio-project-name" className="block text-xs font-semibold text-slate-700">
              {t(locale, "studio.projectName")}
            </label>
            <input
              id="studio-project-name"
              type="text"
              value={cfg.projectName}
              onChange={(e) => setCfg({ ...cfg, projectName: e.target.value })}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
            />
          </div>

          <div>
            <label htmlFor="studio-workspace" className="block text-xs font-semibold text-slate-700">
              {t(locale, "studio.workspace")}
            </label>
            <input
              id="studio-workspace"
              type="text"
              value={cfg.workspacePath}
              onChange={(e) => setCfg({ ...cfg, workspacePath: e.target.value })}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
            />
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="studio-track-a" className="block text-xs font-semibold text-emerald-700">
                {t(locale, "studio.trackA")}
              </label>
              <input
                id="studio-track-a"
                type="text"
                value={cfg.trackAGlobs}
                onChange={(e) => setCfg({ ...cfg, trackAGlobs: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs focus:border-emerald-500 focus:outline-none"
              />
            </div>
            <div>
              <label htmlFor="studio-track-b" className="block text-xs font-semibold text-indigo-700">
                {t(locale, "studio.trackB")}
              </label>
              <input
                id="studio-track-b"
                type="text"
                value={cfg.trackBGlobs}
                onChange={(e) => setCfg({ ...cfg, trackBGlobs: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <div className="sm:col-span-1">
              <label htmlFor="studio-model" className="block text-xs font-semibold text-slate-700">
                {t(locale, "studio.model")}
              </label>
              <input
                id="studio-model"
                list="codex-model-presets"
                value={cfg.model}
                onChange={(e) => setCfg({ ...cfg, model: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
              />
              <datalist id="codex-model-presets">
                <option value="gpt-6.3-astra" />
                <option value="gpt-5.3-codex" />
                <option value="o3" />
              </datalist>
            </div>
            <div>
              <label htmlFor="studio-dev-effort" className="block text-xs font-semibold text-slate-700">
                Dev Effort
              </label>
              <select
                id="studio-dev-effort"
                value={cfg.devEffort}
                onChange={(e) => setCfg({ ...cfg, devEffort: e.target.value as "medium" | "high" })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
              >
                <option value="medium">medium</option>
                <option value="high">high</option>
              </select>
            </div>
            <div>
              <label htmlFor="studio-gate-effort" className="block text-xs font-semibold text-slate-700">
                Gate Effort
              </label>
              <select
                id="studio-gate-effort"
                value={cfg.gateEffort}
                onChange={(e) => setCfg({ ...cfg, gateEffort: e.target.value as "high" | "xhigh" })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
              >
                <option value="high">high</option>
                <option value="xhigh">xhigh</option>
              </select>
            </div>
          </div>

          <div>
            <label htmlFor="studio-shots" className="block text-xs font-semibold text-slate-700">
              {t(locale, "studio.screenshots")}
            </label>
            <input
              id="studio-shots"
              type="text"
              value={cfg.screenshots}
              onChange={(e) => setCfg({ ...cfg, screenshots: e.target.value })}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
            />
          </div>

          <div>
            <label htmlFor="studio-globs" className="block text-xs font-semibold text-slate-700">
              {t(locale, "studio.bundleGlobs")}
            </label>
            <textarea
              id="studio-globs"
              rows={2}
              value={cfg.bundleGlobs}
              onChange={(e) => setCfg({ ...cfg, bundleGlobs: e.target.value })}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
            />
          </div>
        </div>

        {/* Live Code Preview */}
        <div className="flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-slate-950 shadow-sm lg:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-900 px-4 py-2.5">
            <div className="flex flex-wrap items-center gap-1">
              {tabs.map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setOutTab(tab.id)}
                  className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                    outTab === tab.id
                      ? "bg-indigo-600 text-white"
                      : "text-slate-300 hover:bg-slate-800 hover:text-white"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={handleCopy}
                className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1 text-xs font-semibold text-slate-100 hover:bg-slate-700"
              >
                {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                {copied ? t(locale, "btn.copied") : t(locale, "btn.copy")}
              </button>
              <button
                type="button"
                onClick={handleDownload}
                className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-emerald-500"
              >
                <Download className="h-3.5 w-3.5" />
                {t(locale, "btn.download")}
              </button>
            </div>
          </div>

          <pre
            data-testid="studio-output"
            className="custom-scroll flex-1 overflow-auto p-5 text-xs leading-relaxed text-slate-100"
          >
            <code>{output}</code>
          </pre>
        </div>
      </div>
    </section>
  );
}
