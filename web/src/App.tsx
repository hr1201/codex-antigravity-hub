import { useEffect, useState } from "react";
import { HeaderBar, type ActiveTab } from "./components/HeaderBar";
import { WorkflowCanvas } from "./components/WorkflowCanvas";
import { NodeInspector } from "./components/NodeInspector";
import { ModelRedlinesModal } from "./components/ModelRedlinesModal";
import { PromptStudio } from "./components/PromptStudio";
import { CaseReplayView } from "./components/CaseReplayView";
import { LocalConsoleView } from "./components/LocalConsoleView";
import { ALL_WORKFLOW_NODES, type AtlasViewId, type Locale } from "./data/workflowData";
import { probeLocalHealth, type LocalHealth } from "./utils/apiClient";

export default function App() {
  const [locale, setLocale] = useState<Locale>("zh-CN");
  const [activeTab, setActiveTab] = useState<ActiveTab>("atlas");
  const [atlasView, setAtlasView] = useState<AtlasViewId>("hub");
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>("N09");
  const [redlinesOpen, setRedlinesOpen] = useState(false);
  const [health, setHealth] = useState<LocalHealth>({ connected: false });

  useEffect(() => {
    let alive = true;
    probeLocalHealth().then((h) => {
      if (alive) setHealth(h);
    });
    return () => {
      alive = false;
    };
  }, []);

  const selectedNode = ALL_WORKFLOW_NODES.find((n) => n.id === selectedNodeId) ?? null;

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-slate-900">
      <HeaderBar
        locale={locale}
        onToggleLocale={() => setLocale((prev) => (prev === "zh-CN" ? "en-US" : "zh-CN"))}
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        onOpenRedlines={() => setRedlinesOpen(true)}
        health={health}
      />

      <main className="mx-auto max-w-[1600px] overflow-x-clip px-4 py-5 sm:px-6">
        {activeTab === "atlas" && (
          <div className="grid gap-5 xl:grid-cols-12">
            <div className="min-w-0 xl:col-span-9">
              <WorkflowCanvas
                locale={locale}
                atlasView={atlasView}
                onChangeAtlasView={(next) => {
                  setAtlasView(next);
                  setSelectedNodeId(next === "three-party" ? "T13" : "N09");
                }}
                selectedNodeId={selectedNodeId}
                onSelectNode={(id) => setSelectedNodeId(id)}
                onOpenRedlines={() => setRedlinesOpen(true)}
              />
            </div>
            <div className="min-w-0 xl:col-span-3">
              <NodeInspector
                locale={locale}
                node={selectedNode}
                onClose={() => setSelectedNodeId(null)}
              />
            </div>
          </div>
        )}

        {activeTab === "studio" && <PromptStudio locale={locale} />}
        {activeTab === "replay" && <CaseReplayView locale={locale} />}
        {activeTab === "console" && <LocalConsoleView locale={locale} health={health} />}
      </main>

      <ModelRedlinesModal
        locale={locale}
        open={redlinesOpen}
        defaultView={atlasView}
        onClose={() => setRedlinesOpen(false)}
      />
    </div>
  );
}
