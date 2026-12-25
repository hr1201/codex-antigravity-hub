import { BookOpen, Cpu, ExternalLink, GitBranch, Globe, PlayCircle, ShieldAlert, Terminal } from "lucide-react";
import type { Locale } from "../data/workflowData";
import { t } from "../data/i18n";
import type { LocalHealth } from "../utils/apiClient";

export type ActiveTab = "atlas" | "studio" | "replay" | "console";

interface HeaderBarProps {
  locale: Locale;
  onToggleLocale: () => void;
  activeTab: ActiveTab;
  onSelectTab: (tab: ActiveTab) => void;
  onOpenRedlines: () => void;
  health: LocalHealth;
}

export function HeaderBar({
  locale,
  onToggleLocale,
  activeTab,
  onSelectTab,
  onOpenRedlines,
  health,
}: HeaderBarProps) {
  const tabs: Array<{ id: ActiveTab; label: string; icon: typeof GitBranch }> = [
    { id: "atlas", label: t(locale, "nav.atlas"), icon: GitBranch },
    { id: "studio", label: t(locale, "nav.studio"), icon: BookOpen },
    { id: "replay", label: t(locale, "nav.replay"), icon: PlayCircle },
    { id: "console", label: t(locale, "nav.console"), icon: Terminal },
  ];

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-600 to-emerald-600 text-white shadow-sm">
            <Cpu className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="truncate text-base font-bold tracking-tight text-slate-900 sm:text-lg">
                {t(locale, "app.title")}
              </h1>
              <span
                className={`hidden items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium sm:inline-flex ${
                  health.connected
                    ? "border border-emerald-200 bg-emerald-50 text-emerald-700"
                    : "border border-slate-200 bg-slate-100 text-slate-600"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    health.connected ? "animate-pulse bg-emerald-500" : "bg-slate-400"
                  }`}
                />
                {health.connected ? t(locale, "mode.local") : t(locale, "mode.static")}
              </span>
            </div>
            <p className="hidden truncate text-xs text-slate-500 md:block">{t(locale, "app.subtitle")}</p>
          </div>
        </div>

        <nav className="order-3 flex w-full items-center gap-1 overflow-x-auto pb-0.5 lg:order-2 lg:w-auto lg:pb-0">
          {tabs.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => onSelectTab(tab.id)}
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                  active
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                }`}
              >
                <Icon className="h-4 w-4" />
                {tab.label}
              </button>
            );
          })}
        </nav>

        <div className="order-2 flex items-center gap-2 lg:order-3">
          <button
            type="button"
            onClick={onOpenRedlines}
            className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-xs font-semibold text-rose-700 transition hover:bg-rose-100"
          >
            <ShieldAlert className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">{t(locale, "btn.redlines")}</span>
          </button>

          <button
            type="button"
            data-testid="locale-toggle"
            onClick={onToggleLocale}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50"
          >
            <Globe className="h-3.5 w-3.5 text-indigo-600" />
            {locale === "zh-CN" ? "EN" : "中文"}
          </button>

          <a
            href="https://github.com/hr1201/codex-antigravity-hub"
            target="_blank"
            rel="noreferrer"
            className="hidden items-center gap-1 rounded-lg border border-slate-200 bg-slate-900 px-2.5 py-1.5 text-xs font-semibold text-white transition hover:bg-slate-800 xl:inline-flex"
          >
            {t(locale, "btn.github")}
            <ExternalLink className="h-3 w-3" />
          </a>
        </div>
      </div>
    </header>
  );
}
