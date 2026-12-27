import { useState } from "react";
import { AlertTriangle, Check, Copy, Cpu, Lightbulb, Lock, MousePointerClick, X } from "lucide-react";
import { ALL_SWIMLANES, type Locale, type WorkflowNode } from "../data/workflowData";
import { t } from "../data/i18n";

interface NodeInspectorProps {
  locale: Locale;
  node: WorkflowNode | null;
  onClose: () => void;
}

export function NodeInspector({ locale, node, onClose }: NodeInspectorProps) {
  const [copied, setCopied] = useState(false);

  if (!node) {
    return (
      <aside className="flex h-full flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-white/80 p-8 text-center">
        <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-600">
          <MousePointerClick className="h-6 w-6" />
        </div>
        <h3 className="text-sm font-bold text-slate-900">{t(locale, "inspector.emptyTitle")}</h3>
        <p className="mt-2 max-w-xs text-xs leading-relaxed text-slate-500">
          {t(locale, "inspector.emptyBody")}
        </p>
      </aside>
    );
  }

  const lane = ALL_SWIMLANES.find((l) => l.id === node.lane)!;

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(node.snippet);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  return (
    <aside
      data-testid="node-inspector"
      className="custom-scroll flex max-h-[710px] flex-col overflow-y-auto rounded-2xl border border-slate-200 bg-white shadow-sm"
    >
      <div
        style={{ backgroundColor: lane.bgTint, borderColor: lane.borderTint }}
        className="flex items-start justify-between gap-3 border-b px-5 py-4"
      >
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span
              style={{ backgroundColor: lane.badgeBg, color: lane.badgeText }}
              className="rounded-md px-2 py-0.5 font-mono text-xs font-bold"
            >
              {node.id}
            </span>
            <span className="text-xs font-semibold text-slate-600">{lane.title[locale]}</span>
          </div>
          <h3 className="mt-1.5 text-base font-bold text-slate-900">{node.title[locale]}</h3>
          <p className="text-xs text-slate-600">{node.subtitle[locale]}</p>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label={t(locale, "btn.close")}
          className="rounded-lg p-1 text-slate-500 hover:bg-white/70 hover:text-slate-900"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="space-y-4 p-5 text-xs">
        <p className="leading-relaxed text-slate-700">{node.summary[locale]}</p>

        {/* Model + Sandbox grid */}
        <div className="grid grid-cols-2 gap-2.5">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-500">
              <Cpu className="h-3.5 w-3.5 text-indigo-600" />
              {t(locale, "inspector.model")}
            </div>
            <div className="mt-1 font-mono text-xs font-bold text-slate-900">
              {node.model}
              {node.effort !== "—" ? ` · ${node.effort}` : ""}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-500">
              <Lock className="h-3.5 w-3.5 text-emerald-600" />
              {t(locale, "inspector.sandbox")}
            </div>
            <div className="mt-1 font-mono text-xs font-bold text-slate-900">{node.sandbox}</div>
          </div>
        </div>

        {/* Inputs & Outputs */}
        <div className="grid grid-cols-2 gap-3">
          <div>
            <h4 className="mb-1.5 font-semibold text-slate-900">{t(locale, "inspector.inputs")}</h4>
            <ul className="space-y-1 text-slate-600">
              {node.inputs[locale].map((item) => (
                <li key={item} className="flex gap-1.5">
                  <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-indigo-400" />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h4 className="mb-1.5 font-semibold text-slate-900">{t(locale, "inspector.outputs")}</h4>
            <ul className="space-y-1 text-slate-600">
              {node.outputs[locale].map((item) => (
                <li key={item} className="flex gap-1.5">
                  <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-500" />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>

        {/* Hard Redlines */}
        <div className="rounded-xl border border-rose-200 bg-rose-50/70 p-3.5">
          <div className="mb-1.5 flex items-center gap-1.5 font-bold text-rose-800">
            <AlertTriangle className="h-3.5 w-3.5" />
            {t(locale, "inspector.redlines")}
          </div>
          <ul className="space-y-1 text-rose-900">
            {node.redlines[locale].map((rule) => (
              <li key={rule}>• {rule}</li>
            ))}
          </ul>
        </div>

        {/* Windows Tip */}
        <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3.5">
          <div className="mb-1 flex items-center gap-1.5 font-bold text-amber-900">
            <Lightbulb className="h-3.5 w-3.5" />
            {t(locale, "inspector.winTips")}
          </div>
          <p className="leading-relaxed text-amber-950">{node.windowsTips[locale]}</p>
        </div>

        {/* Copyable snippet */}
        <div>
          <div className="mb-1.5 flex items-center justify-between">
            <span className="font-semibold text-slate-900">{t(locale, "inspector.snippet")}</span>
            <button
              type="button"
              onClick={handleCopy}
              className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50"
            >
              {copied ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
              {copied ? t(locale, "btn.copied") : t(locale, "btn.copy")}
            </button>
          </div>
          <pre className="custom-scroll overflow-x-auto rounded-xl bg-slate-900 p-3 text-[11px] leading-relaxed text-slate-100">
            <code>{node.snippet}</code>
          </pre>
        </div>
      </div>
    </aside>
  );
}
