import { useRef, useState } from "react";
import { Layers, Minus, Plus, RotateCcw, ShieldAlert, Workflow } from "lucide-react";
import {
  CANVAS_HEIGHT,
  CANVAS_WIDTH,
  STAGES,
  SWIMLANES,
  THREE_PARTY_CANVAS_HEIGHT,
  THREE_PARTY_CANVAS_WIDTH,
  THREE_PARTY_EDGES,
  THREE_PARTY_NODES,
  THREE_PARTY_STAGE_HEADERS,
  THREE_PARTY_STAGES,
  THREE_PARTY_SUBZONES,
  THREE_PARTY_SWIMLANES,
  WORKFLOW_EDGES,
  WORKFLOW_NODES,
  type AtlasViewId,
  type EdgeKind,
  type Locale,
  type StageFilter,
  type WorkflowEdge,
  type WorkflowNode,
} from "../data/workflowData";
import { t } from "../data/i18n";
import { buildEdgeGeometry } from "./workflowGeometry";

interface WorkflowCanvasProps {
  locale: Locale;
  atlasView: AtlasViewId;
  onChangeAtlasView: (view: AtlasViewId) => void;
  selectedNodeId: string | null;
  onSelectNode: (nodeId: string) => void;
  onOpenRedlines: () => void;
}

const EDGE_COLORS: Record<EdgeKind, string> = {
  main: "#2563EB",
  pass: "#059669",
  feedback: "#D97706",
  reject: "#E11D48",
};

export function WorkflowCanvas({
  locale,
  atlasView,
  onChangeAtlasView,
  selectedNodeId,
  onSelectNode,
  onOpenRedlines,
}: WorkflowCanvasProps) {
  const [stageFilter, setStageFilter] = useState<StageFilter>("all");
  const [zoom, setZoom] = useState(0.68);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const dragRef = useRef<{ active: boolean; sx: number; sy: number; ox: number; oy: number }>({
    active: false,
    sx: 0,
    sy: 0,
    ox: 0,
    oy: 0,
  });

  const isThreeParty = atlasView === "three-party";
  const canvasW = isThreeParty ? THREE_PARTY_CANVAS_WIDTH : CANVAS_WIDTH;
  const canvasH = isThreeParty ? THREE_PARTY_CANVAS_HEIGHT : CANVAS_HEIGHT;
  const activeStages = isThreeParty ? THREE_PARTY_STAGES : STAGES;
  const activeLanes = isThreeParty ? THREE_PARTY_SWIMLANES : SWIMLANES;
  const activeNodes = isThreeParty ? THREE_PARTY_NODES : WORKFLOW_NODES;
  const activeEdges = isThreeParty ? THREE_PARTY_EDGES : WORKFLOW_EDGES;

  const nodeMap = new Map(activeNodes.map((n) => [n.id, n]));
  const laneMap = new Map(activeLanes.map((l) => [l.id, l]));

  const isNodeHighlighted = (node: WorkflowNode) => stageFilter === "all" || node.stage === stageFilter;
  const isEdgeHighlighted = (edge: WorkflowEdge) => {
    if (stageFilter === "all") return true;
    const s = nodeMap.get(edge.from);
    const d = nodeMap.get(edge.to);
    return s?.stage === stageFilter || d?.stage === stageFilter;
  };

  const handleSwitchView = (next: AtlasViewId) => {
    if (next === atlasView) return;
    setStageFilter("all");
    setPan({ x: 0, y: 0 });
    onChangeAtlasView(next);
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if ((e.target as HTMLElement).closest("button")) return;
    dragRef.current = { active: true, sx: e.clientX, sy: e.clientY, ox: pan.x, oy: pan.y };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!dragRef.current.active) return;
    setPan({
      x: dragRef.current.ox + (e.clientX - dragRef.current.sx),
      y: dragRef.current.oy + (e.clientY - dragRef.current.sy),
    });
  };

  const handlePointerUp = () => {
    dragRef.current.active = false;
  };

  return (
    <div className="flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
      {/* Dual-view switcher bar (Hub Coordination vs Three-Party Workflow) */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-100/75 px-4 py-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            data-testid="atlas-view-hub"
            onClick={() => handleSwitchView("hub")}
            className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-bold transition ${
              !isThreeParty
                ? "bg-white text-indigo-700 shadow-xs ring-1 ring-slate-200"
                : "text-slate-600 hover:bg-white/60 hover:text-slate-900"
            }`}
          >
            <Workflow className="h-3.5 w-3.5" />
            {t(locale, "atlas.viewHub")}
          </button>
          <button
            type="button"
            data-testid="atlas-view-three-party"
            onClick={() => handleSwitchView("three-party")}
            className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-bold transition ${
              isThreeParty
                ? "bg-white text-indigo-700 shadow-xs ring-1 ring-slate-200"
                : "text-slate-600 hover:bg-white/60 hover:text-slate-900"
            }`}
          >
            <Layers className="h-3.5 w-3.5" />
            {t(locale, "atlas.viewThreeParty")}
          </button>
        </div>

        <button
          type="button"
          data-testid="canvas-matrix-btn"
          onClick={onOpenRedlines}
          className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-semibold transition ${
            isThreeParty
              ? "border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100"
              : "border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100"
          }`}
        >
          <ShieldAlert className="h-3.5 w-3.5" />
          {t(locale, isThreeParty ? "atlas.fullModelBtn" : "atlas.redlinesBtn")}
        </button>
      </div>

      {/* Stage filter & zoom control toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/80 px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-1.5">
          {activeStages.map((st) => {
            const active = stageFilter === st.id;
            return (
              <button
                key={String(st.id)}
                type="button"
                onClick={() => setStageFilter(st.id)}
                className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
                  active
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "border border-slate-200 bg-white text-slate-600 hover:border-indigo-300 hover:text-indigo-700"
                }`}
              >
                {st.label[locale]}
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-2">
          <span className="hidden text-xs text-slate-500 xl:inline">{t(locale, "atlas.hint")}</span>
          <div className="inline-flex items-center rounded-lg border border-slate-200 bg-white p-0.5 shadow-xs">
            <button
              type="button"
              aria-label={t(locale, "btn.zoomOut")}
              onClick={() => setZoom((z) => Math.max(0.55, Number((z - 0.1).toFixed(2))))}
              className="rounded-md p-1 text-slate-600 hover:bg-slate-100"
            >
              <Minus className="h-3.5 w-3.5" />
            </button>
            <span className="min-w-[42px] text-center text-xs font-mono font-medium text-slate-700">
              {Math.round(zoom * 100)}%
            </span>
            <button
              type="button"
              aria-label={t(locale, "btn.zoomIn")}
              onClick={() => setZoom((z) => Math.min(1.35, Number((z + 0.1).toFixed(2))))}
              className="rounded-md p-1 text-slate-600 hover:bg-slate-100"
            >
              <Plus className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => {
                setZoom(0.68);
                setPan({ x: 0, y: 0 });
                setStageFilter("all");
              }}
              className="ml-0.5 inline-flex items-center gap-1 rounded-md border-l border-slate-200 px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100"
            >
              <RotateCcw className="h-3 w-3" />
              {t(locale, "btn.reset")}
            </button>
          </div>
        </div>
      </div>

      {/* Interactive Blueprint Canvas */}
      <div
        className="blueprint-grid custom-scroll relative h-[640px] w-full cursor-grab overflow-auto active:cursor-grabbing"
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerLeave={handlePointerUp}
        onWheel={(e) => {
          if (e.ctrlKey || e.metaKey) {
            e.preventDefault();
            const delta = e.deltaY < 0 ? 0.06 : -0.06;
            setZoom((z) => Math.max(0.55, Math.min(1.35, Number((z + delta).toFixed(2)))));
          }
        }}
      >
        <div
          style={{
            width: canvasW,
            height: canvasH,
            transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
            transformOrigin: "top left",
          }}
          className="relative transition-transform duration-75"
        >
          {/* Three-Party Stage Column Header Pills */}
          {isThreeParty &&
            THREE_PARTY_STAGE_HEADERS.map((sh) => (
              <div
                key={sh.stage}
                style={{ left: sh.x, top: 12, width: sh.w }}
                className="pointer-events-none absolute flex h-7 items-center justify-center rounded-full border border-slate-200 bg-white/95 px-3 text-[11px] font-bold text-slate-600 shadow-2xs"
              >
                {sh.label[locale]}
              </div>
            ))}

          {/* 4 Swimlane Bands */}
          {activeLanes.map((lane) => (
            <div
              key={lane.id}
              style={{
                top: lane.y,
                height: lane.height,
                borderColor: lane.borderTint,
              }}
              className="absolute left-3 right-3 flex rounded-2xl border bg-white/80 shadow-xs"
            >
              <div
                style={{
                  backgroundColor: lane.bgTint,
                  borderColor: lane.borderTint,
                }}
                className="flex w-[172px] shrink-0 flex-col justify-center rounded-l-2xl border-r px-4"
              >
                <span
                  style={{ color: lane.accent }}
                  className="text-sm font-bold tracking-tight"
                >
                  {lane.title[locale]}
                </span>
                <span className="mt-1 text-[11px] leading-snug text-slate-600">
                  {lane.subtitle[locale]}
                </span>
              </div>
            </div>
          ))}

          {/* Three-Party Sub-Zones (Workstation Local vs Secondary Host SSH) + Unified Subagent Cap Note */}
          {isThreeParty && (
            <>
              {THREE_PARTY_SUBZONES.map((sz) => (
                <div
                  key={sz.id}
                  style={{
                    left: sz.x,
                    top: sz.y,
                    width: sz.w,
                    height: sz.h,
                    borderColor: sz.borderColor,
                  }}
                  className="pointer-events-none absolute rounded-xl border border-dashed bg-amber-50/25 px-3 pt-2"
                >
                  <span style={{ color: sz.titleColor }} className="text-[11px] font-bold">
                    {sz.title[locale]}
                  </span>
                </div>
              ))}
              <div
                style={{ left: 196, top: 752, width: 1420 }}
                className="pointer-events-none absolute rounded-lg border border-amber-200/80 bg-amber-50/85 px-3.5 py-2 text-[11px] font-medium text-amber-950"
              >
                {t(locale, "atlas.subagentNote")}
              </div>
            </>
          )}

          {/* Directional SVG Edge Layer */}
          <svg
            width={canvasW}
            height={canvasH}
            className="pointer-events-none absolute inset-0"
          >
            <defs>
              {(["main", "pass", "feedback", "reject"] as EdgeKind[]).map((k) => (
                <marker
                  key={k}
                  id={`arrow-${atlasView}-${k}`}
                  viewBox="0 0 10 10"
                  refX="8.5"
                  refY="5"
                  markerWidth="6.5"
                  markerHeight="6.5"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 1 L 10 5 L 0 9 z" fill={EDGE_COLORS[k]} />
                </marker>
              ))}
            </defs>

            {activeEdges.map((edge) => {
              const { d, lx, ly, pillW, pillH } = buildEdgeGeometry(edge, nodeMap, locale);
              const active = isEdgeHighlighted(edge);
              const color = EDGE_COLORS[edge.kind];
              const dashed = edge.kind === "reject" || edge.kind === "feedback";
              return (
                <g key={edge.id} style={{ opacity: active ? 1 : 0.18 }} className="transition-opacity duration-200">
                  <path
                    d={d}
                    fill="none"
                    stroke={color}
                    strokeWidth={active ? 2.2 : 1.5}
                    strokeDasharray={dashed ? "6 4" : undefined}
                    markerEnd={`url(#arrow-${atlasView}-${edge.kind})`}
                  />
                  {edge.label && (() => {
                    const labelStr = edge.label[locale];
                    return (
                      <g transform={`translate(${lx}, ${ly})`}>
                        <rect
                          x={-pillW / 2}
                          y={-pillH / 2}
                          width={pillW}
                          height={pillH}
                          rx={10}
                          fill="#FFFFFF"
                          stroke={color}
                          strokeOpacity={0.35}
                        />
                        <text
                          x={0}
                          y={3.5}
                          textAnchor="middle"
                          fontSize={10}
                          fontWeight={600}
                          fill={color}
                        >
                          {labelStr}
                        </text>
                      </g>
                    );
                  })()}
                </g>
              );
            })}
          </svg>

          {/* Clickable Node Cards */}
          {activeNodes.map((node) => {
            const lane = laneMap.get(node.lane)!;
            const active = isNodeHighlighted(node);
            const selected = selectedNodeId === node.id;
            const isGate = node.kind === "gate";
            const isDecision = node.kind === "decision";
            return (
              <button
                key={node.id}
                type="button"
                data-testid={`workflow-node-${node.id}`}
                onClick={() => onSelectNode(node.id)}
                style={{
                  left: node.x,
                  top: node.y,
                  width: node.w,
                  height: node.h,
                  borderColor: selected ? lane.accent : isGate ? "#059669" : isDecision ? "#E11D48" : lane.borderTint,
                  opacity: active ? 1 : 0.28,
                }}
                className={`group absolute flex flex-col justify-between rounded-xl border-2 bg-white px-3 py-2 text-left shadow-xs transition-all duration-150 hover:-translate-y-0.5 hover:shadow-md ${
                  node.dashed ? "border-dashed" : ""
                } ${selected ? "ring-4 ring-indigo-100" : ""} ${
                  isDecision ? "bg-rose-50/40" : ""
                } ${isGate ? "bg-emerald-50/50" : ""}`}
              >
                <div className="flex items-start justify-between gap-1">
                  <span className="line-clamp-1 text-xs font-bold text-slate-900 group-hover:text-indigo-700">
                    {node.title[locale]}
                  </span>
                  <span
                    style={{ backgroundColor: lane.badgeBg, color: lane.badgeText }}
                    className="shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] font-bold"
                  >
                    {node.id}
                  </span>
                </div>

                <p className="line-clamp-1 text-[11px] text-slate-500">{node.subtitle[locale]}</p>

                <div className="flex items-center justify-between gap-1 pt-0.5">
                  <span
                    style={{ backgroundColor: lane.bgTint, color: lane.accent }}
                    className="truncate rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold"
                  >
                    {node.model}
                  </span>
                  {node.effort !== "—" && (
                    <span
                      className={`shrink-0 rounded-full px-1.5 py-0.5 font-mono text-[10px] font-bold ${
                        node.effort.toLowerCase().includes("xhigh") || node.effort.includes("XH")
                          ? "bg-emerald-600 text-white"
                          : "bg-indigo-50 text-indigo-700"
                      }`}
                    >
                      {node.effort}
                    </span>
                  )}
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Bottom Legend Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50 px-4 py-2 text-xs text-slate-600">
        <div className="flex flex-wrap items-center gap-4">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-0.5 w-5 rounded bg-indigo-600" />
            {t(locale, "atlas.legend.main")}
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-0.5 w-5 rounded bg-emerald-600" />
            {t(locale, "atlas.legend.pass")}
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-0.5 w-5 border-t-2 border-dashed border-amber-600" />
            {t(locale, "atlas.legend.feedback")}
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-0.5 w-5 border-t-2 border-dashed border-rose-600" />
            {t(locale, "atlas.legend.reject")}
          </span>
        </div>
        {isThreeParty && (
          <span className="font-mono text-[11px] font-medium text-slate-500">
            {t(locale, "atlas.legend.effortNote")}
          </span>
        )}
      </div>
    </div>
  );
}
