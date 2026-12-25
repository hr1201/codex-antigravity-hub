import { useRef, useState } from "react";
import { Minus, Plus, RotateCcw } from "lucide-react";
import {
  CANVAS_HEIGHT,
  CANVAS_WIDTH,
  STAGES,
  SWIMLANES,
  WORKFLOW_EDGES,
  WORKFLOW_NODES,
  type EdgeKind,
  type Locale,
  type StageFilter,
  type WorkflowEdge,
  type WorkflowNode,
} from "../data/workflowData";
import { t } from "../data/i18n";

interface WorkflowCanvasProps {
  locale: Locale;
  selectedNodeId: string | null;
  onSelectNode: (nodeId: string) => void;
}

const EDGE_COLORS: Record<EdgeKind, string> = {
  main: "#2563EB",
  pass: "#059669",
  feedback: "#D97706",
  reject: "#E11D48",
};

function anchorPoint(node: WorkflowNode, side: "left" | "right" | "top" | "bottom"): [number, number] {
  if (side === "left") return [node.x, node.y + node.h / 2];
  if (side === "right") return [node.x + node.w, node.y + node.h / 2];
  if (side === "top") return [node.x + node.w / 2, node.y];
  return [node.x + node.w / 2, node.y + node.h];
}

function buildEdgePath(edge: WorkflowEdge, byId: Map<string, WorkflowNode>): { d: string; lx: number; ly: number } {
  const src = byId.get(edge.from);
  const dst = byId.get(edge.to);
  if (!src || !dst) return { d: "", lx: 0, ly: 0 };

  const fromSide = edge.fromSide ?? "right";
  const toSide = edge.toSide ?? "left";
  const [x1, y1] = anchorPoint(src, fromSide);
  const [x2, y2] = anchorPoint(dst, toSide);

  if (edge.bendY !== undefined) {
    const midX = (x1 + x2) / 2;
    const d = `M ${x1} ${y1} C ${x1 + 36} ${edge.bendY}, ${x2 - 36} ${edge.bendY}, ${x2} ${y2}`;
    return { d, lx: midX, ly: edge.bendY - 8 };
  }

  let cx1 = x1;
  let cy1 = y1;
  let cx2 = x2;
  let cy2 = y2;
  const dx = Math.abs(x2 - x1);
  const dy = Math.abs(y2 - y1);
  const pullX = Math.max(36, Math.min(110, dx * 0.45));
  const pullY = Math.max(30, Math.min(90, dy * 0.45));

  if (fromSide === "right") cx1 += pullX;
  if (fromSide === "left") cx1 -= pullX;
  if (fromSide === "bottom") cy1 += pullY;
  if (fromSide === "top") cy1 -= pullY;

  if (toSide === "right") cx2 += pullX;
  if (toSide === "left") cx2 -= pullX;
  if (toSide === "bottom") cy2 += pullY;
  if (toSide === "top") cy2 -= pullY;

  const d = `M ${x1} ${y1} C ${cx1} ${cy1}, ${cx2} ${cy2}, ${x2} ${y2}`;
  // Bezier midpoint at t=0.5
  const lx = 0.125 * x1 + 0.375 * cx1 + 0.375 * cx2 + 0.125 * x2;
  const ly = 0.125 * y1 + 0.375 * cy1 + 0.375 * cy2 + 0.125 * y2;
  return { d, lx, ly };
}

export function WorkflowCanvas({
  locale,
  selectedNodeId,
  onSelectNode,
}: WorkflowCanvasProps) {
  const [stageFilter, setStageFilter] = useState<StageFilter>("all");
  const [zoom, setZoom] = useState(0.73);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const dragRef = useRef<{ active: boolean; sx: number; sy: number; ox: number; oy: number }>({
    active: false,
    sx: 0,
    sy: 0,
    ox: 0,
    oy: 0,
  });

  const nodeMap = new Map(WORKFLOW_NODES.map((n) => [n.id, n]));
  const laneMap = new Map(SWIMLANES.map((l) => [l.id, l]));

  const isNodeHighlighted = (node: WorkflowNode) => stageFilter === "all" || node.stage === stageFilter;
  const isEdgeHighlighted = (edge: WorkflowEdge) => {
    if (stageFilter === "all") return true;
    const s = nodeMap.get(edge.from);
    const d = nodeMap.get(edge.to);
    return s?.stage === stageFilter || d?.stage === stageFilter;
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
      {/* Stage filter & zoom control toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/80 px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-1.5">
          {STAGES.map((st) => {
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
              onClick={() => setZoom((z) => Math.max(0.6, Number((z - 0.1).toFixed(2))))}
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
                setZoom(0.73);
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
            setZoom((z) => Math.max(0.6, Math.min(1.35, Number((z + delta).toFixed(2)))));
          }
        }}
      >
        <div
          style={{
            width: CANVAS_WIDTH,
            height: CANVAS_HEIGHT,
            transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
            transformOrigin: "top left",
          }}
          className="relative transition-transform duration-75"
        >
          {/* 4 Swimlane Bands */}
          {SWIMLANES.map((lane) => (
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

          {/* Directional SVG Edge Layer */}
          <svg
            width={CANVAS_WIDTH}
            height={CANVAS_HEIGHT}
            className="pointer-events-none absolute inset-0"
          >
            <defs>
              {(["main", "pass", "feedback", "reject"] as EdgeKind[]).map((k) => (
                <marker
                  key={k}
                  id={`arrow-${k}`}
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

            {WORKFLOW_EDGES.map((edge) => {
              const { d, lx, ly } = buildEdgePath(edge, nodeMap);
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
                    markerEnd={`url(#arrow-${edge.kind})`}
                  />
                  {edge.label && (
                    <g transform={`translate(${lx}, ${ly})`}>
                      <rect
                        x={-41}
                        y={-10}
                        width={82}
                        height={20}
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
                        {edge.label[locale]}
                      </text>
                    </g>
                  )}
                </g>
              );
            })}
          </svg>

          {/* 14 Clickable Node Cards */}
          {WORKFLOW_NODES.map((node) => {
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
                  borderColor: selected ? lane.accent : isGate ? "#059669" : lane.borderTint,
                  opacity: active ? 1 : 0.28,
                }}
                className={`group absolute flex flex-col justify-between rounded-xl border-2 bg-white px-3 py-2 text-left shadow-xs transition-all duration-150 hover:-translate-y-0.5 hover:shadow-md ${
                  selected ? "ring-4 ring-indigo-100" : ""
                } ${isDecision ? "bg-amber-50/40" : ""} ${isGate ? "bg-emerald-50/50" : ""}`}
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
                  <span className="truncate rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-medium text-slate-700">
                    {node.model}
                  </span>
                  {node.effort !== "—" && (
                    <span
                      className={`shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] font-bold ${
                        node.effort === "xhigh"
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
      <div className="flex flex-wrap items-center gap-4 border-t border-slate-200 bg-slate-50 px-4 py-2 text-xs text-slate-600">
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
    </div>
  );
}
