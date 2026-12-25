import { useState } from "react";
import { CheckCircle2, ShieldAlert, ShieldCheck, XCircle } from "lucide-react";
import { BUG_HIGHLIGHTS, CASE_ROUNDS } from "../data/caseReplayData";
import type { Locale } from "../data/workflowData";
import { t } from "../data/i18n";

export function CaseReplayView({ locale }: { locale: Locale }) {
  const [idx, setIdx] = useState(0);
  const current = CASE_ROUNDS[idx];

  return (
    <section className="space-y-6">
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
        <h2 className="text-base font-bold text-slate-900">{t(locale, "replay.title")}</h2>
        <p className="mt-1 text-xs text-slate-600">{t(locale, "replay.subtitle")}</p>

        {/* Interactive round timeline bar */}
        <div className="mt-4 grid gap-2 sm:grid-cols-5">
          {CASE_ROUNDS.map((r, i) => {
            const active = i === idx;
            const pass = r.verdict === "PASS";
            return (
              <button
                key={r.round}
                type="button"
                onClick={() => setIdx(i)}
                className={`flex flex-col items-start rounded-xl border p-3 text-left transition ${
                  active
                    ? pass
                      ? "border-emerald-500 bg-emerald-50 ring-2 ring-emerald-200"
                      : "border-indigo-500 bg-indigo-50 ring-2 ring-indigo-200"
                    : "border-slate-200 bg-slate-50/70 hover:bg-white"
                }`}
              >
                <div className="flex w-full items-center justify-between">
                  <span className="text-xs font-bold text-slate-900">{r.round}</span>
                  <span
                    className={`inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 font-mono text-[10px] font-bold ${
                      pass ? "bg-emerald-600 text-white" : "bg-rose-100 text-rose-700"
                    }`}
                  >
                    {pass ? <CheckCircle2 className="h-3 w-3" /> : <XCircle className="h-3 w-3" />}
                    {r.verdict}
                  </span>
                </div>
                <div className="mt-2 flex items-center gap-2 font-mono text-[11px] text-slate-600">
                  <span>P0: {r.p0}</span>
                  <span>P1: {r.p1}</span>
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Selected Round Detail Card */}
      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-4">
          <div className="flex items-center gap-3">
            <span
              className={`flex h-10 w-10 items-center justify-center rounded-xl ${
                current.verdict === "PASS" ? "bg-emerald-100 text-emerald-700" : "bg-rose-100 text-rose-700"
              }`}
            >
              {current.verdict === "PASS" ? <ShieldCheck className="h-5 w-5" /> : <ShieldAlert className="h-5 w-5" />}
            </span>
            <div>
              <h3 className="text-base font-bold text-slate-900">
                {current.round} · GATE_VERDICT: {current.verdict}
              </h3>
              <p className="text-xs text-slate-500">{current.testsSummary[locale]}</p>
            </div>
          </div>

          <div className="flex items-center gap-2 font-mono text-xs">
            <span className="rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 font-bold text-rose-700">
              P0 = {current.p0}
            </span>
            <span className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 font-bold text-amber-800">
              P1 = {current.p1}
            </span>
            <span className="rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 font-bold text-emerald-700">
              Visual: {current.visual}
            </span>
          </div>
        </div>

        <p className="mt-4 text-sm leading-relaxed text-slate-700">{current.summary[locale]}</p>

        <h4 className="mt-4 text-xs font-bold uppercase tracking-wider text-slate-500">
          {t(locale, "replay.catchesTitle")}
        </h4>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          {current.keyCatches[locale].map((item) => (
            <div key={item} className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-800">
              • {item}
            </div>
          ))}
        </div>
      </div>

      {/* 4 Deep Bug Highlights */}
      <div>
        <h3 className="mb-3 text-sm font-bold text-slate-900">{t(locale, "replay.highlightsTitle")}</h3>
        <div className="grid gap-4 md:grid-cols-2">
          {BUG_HIGHLIGHTS.map((b) => (
            <div key={b.id} className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-700">
                    {b.category[locale]}
                  </span>
                  <div className="flex items-center gap-1.5 font-mono text-[11px]">
                    <span className="rounded bg-rose-600 px-1.5 py-0.5 font-bold text-white">{b.severity}</span>
                    <span className="text-slate-500">{b.roundCaught}</span>
                  </div>
                </div>
                <h4 className="mt-2.5 text-sm font-bold text-slate-900">{b.title[locale]}</h4>

                <div className="mt-3 rounded-xl border border-rose-100 bg-rose-50/50 p-3 text-xs leading-relaxed text-rose-950">
                  <span className="font-bold text-rose-700">{t(locale, "replay.counterexample")}：</span>
                  {b.counterexample[locale]}
                </div>
                <div className="mt-2.5 rounded-xl border border-emerald-100 bg-emerald-50/50 p-3 text-xs leading-relaxed text-emerald-950">
                  <span className="font-bold text-emerald-700">{t(locale, "replay.permanentFix")}：</span>
                  {b.permanentFix[locale]}
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
