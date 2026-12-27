import { useEffect, useState } from "react";
import { ShieldAlert, X } from "lucide-react";
import {
  HARD_REDLINES,
  MODEL_MATRIX,
  THREE_PARTY_MODEL_MATRIX,
  type AtlasViewId,
  type Locale,
} from "../data/workflowData";
import { t } from "../data/i18n";

interface ModelRedlinesModalProps {
  locale: Locale;
  open: boolean;
  defaultView?: AtlasViewId;
  onClose: () => void;
}

export function ModelRedlinesModal({ locale, open, defaultView = "hub", onClose }: ModelRedlinesModalProps) {
  const [matrixTab, setMatrixTab] = useState<AtlasViewId>(defaultView);

  useEffect(() => {
    if (open) setMatrixTab(defaultView);
  }, [open, defaultView]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const activeRows = matrixTab === "three-party" ? THREE_PARTY_MODEL_MATRIX : MODEL_MATRIX;

  return (
    <div
      data-testid="model-redlines-modal"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="custom-scroll max-h-[88vh] w-full max-w-4xl overflow-y-auto rounded-2xl border border-slate-200 bg-white shadow-2xl">
        <div className="sticky top-0 flex items-start justify-between gap-4 border-b border-slate-200 bg-white px-6 py-4">
          <div>
            <h2 className="text-lg font-bold text-slate-900">{t(locale, "modal.title")}</h2>
            <p className="mt-0.5 text-xs text-slate-500">{t(locale, "modal.subtitle")}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100"
          >
            <X className="h-4 w-4" />
            {t(locale, "btn.close")}
          </button>
        </div>

        <div className="space-y-6 p-6">
          {/* Matrix view switcher */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              data-testid="modal-matrix-hub"
              onClick={() => setMatrixTab("hub")}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                matrixTab === "hub"
                  ? "bg-indigo-600 text-white shadow-xs"
                  : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-white"
              }`}
            >
              {t(locale, "modal.tabHub")}
            </button>
            <button
              type="button"
              data-testid="modal-matrix-three-party"
              onClick={() => setMatrixTab("three-party")}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                matrixTab === "three-party"
                  ? "bg-indigo-600 text-white shadow-xs"
                  : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-white"
              }`}
            >
              {t(locale, "modal.tabThreeParty")}
            </button>
          </div>

          <div className="overflow-x-auto rounded-xl border border-slate-200">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                  <th className="px-4 py-2.5 font-semibold">{t(locale, "modal.colRole")}</th>
                  <th className="px-4 py-2.5 font-semibold">{t(locale, "modal.colAgent")}</th>
                  <th className="px-4 py-2.5 font-semibold">{t(locale, "modal.colModel")}</th>
                  <th className="px-4 py-2.5 font-semibold">{t(locale, "modal.colEffort")}</th>
                  <th className="px-4 py-2.5 font-semibold">{t(locale, "modal.colSandbox")}</th>
                  <th className="px-4 py-2.5 font-semibold">{t(locale, "modal.colNote")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {activeRows.map((row) => (
                  <tr key={row.role["en-US"]} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3 font-semibold text-slate-900">{row.role[locale]}</td>
                    <td className="px-4 py-3 text-slate-700">{row.agent}</td>
                    <td className="px-4 py-3 font-mono text-indigo-700">{row.model}</td>
                    <td className="px-4 py-3">
                      <span
                        className={`rounded px-2 py-0.5 font-mono font-bold ${
                          row.effort.toLowerCase().includes("xhigh") || row.effort.includes("XH")
                            ? "bg-emerald-600 text-white"
                            : "bg-slate-100 text-slate-700"
                        }`}
                      >
                        {row.effort}
                      </span>
                    </td>
                    <td className="px-4 py-3 font-mono text-slate-600">{row.sandbox}</td>
                    <td className="px-4 py-3 text-slate-600">{row.quotaNote[locale]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div>
            <h3 className="mb-3 flex items-center gap-2 text-sm font-bold text-rose-800">
              <ShieldAlert className="h-4 w-4" />
              {t(locale, "modal.redlinesTitle")}
            </h3>
            <div className="grid gap-3 sm:grid-cols-2">
              {HARD_REDLINES.map((r) => (
                <div key={r.code} className="rounded-xl border border-rose-200 bg-rose-50/50 p-4">
                  <div className="flex items-center gap-2">
                    <span className="rounded bg-rose-600 px-1.5 py-0.5 font-mono text-[11px] font-bold text-white">
                      {r.code}
                    </span>
                    <span className="text-xs font-bold text-slate-900">{r.title[locale]}</span>
                  </div>
                  <p className="mt-1.5 text-xs leading-relaxed text-slate-700">{r.detail[locale]}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
