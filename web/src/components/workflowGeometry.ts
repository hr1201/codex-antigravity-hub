import type { Locale, WorkflowEdge, WorkflowNode } from "../data/workflowData";

export interface CubicPoints {
  x1: number;
  y1: number;
  cx1: number;
  cy1: number;
  cx2: number;
  cy2: number;
  x2: number;
  y2: number;
}

export interface ComputedEdgeGeometry {
  edge: WorkflowEdge;
  d: string;
  cubic: CubicPoints;
  lx: number;
  ly: number;
  pillW: number;
  pillH: number;
}

export function anchorPoint(
  node: WorkflowNode,
  side: "left" | "right" | "top" | "bottom",
  offsetRatio = 0.5,
): [number, number] {
  if (side === "left") return [node.x, node.y + node.h * offsetRatio];
  if (side === "right") return [node.x + node.w, node.y + node.h * offsetRatio];
  if (side === "top") return [node.x + node.w * offsetRatio, node.y];
  return [node.x + node.w * offsetRatio, node.y + node.h];
}

export function estimatePillWidth(labelText: string): number {
  let units = 0;
  for (const ch of labelText) {
    units += ch.charCodeAt(0) > 0x7f ? 10.5 : 6.2;
  }
  return Math.max(46, Math.min(116, Math.ceil(units + 16)));
}

export function evalCubicAt(c: CubicPoints, t: number): [number, number] {
  const mt = 1 - t;
  const x =
    mt * mt * mt * c.x1 +
    3 * mt * mt * t * c.cx1 +
    3 * mt * t * t * c.cx2 +
    t * t * t * c.x2;
  const y =
    mt * mt * mt * c.y1 +
    3 * mt * mt * t * c.cy1 +
    3 * mt * t * t * c.cy2 +
    t * t * t * c.y2;
  return [x, y];
}

export function buildEdgeGeometry(
  edge: WorkflowEdge,
  byId: Map<string, WorkflowNode>,
  locale: Locale,
): ComputedEdgeGeometry {
  const src = byId.get(edge.from);
  const dst = byId.get(edge.to);
  if (!src || !dst) {
    return {
      edge,
      d: "",
      cubic: { x1: 0, y1: 0, cx1: 0, cy1: 0, cx2: 0, cy2: 0, x2: 0, y2: 0 },
      lx: 0,
      ly: 0,
      pillW: 0,
      pillH: 20,
    };
  }

  const fromSide = edge.fromSide ?? "right";
  const toSide = edge.toSide ?? "left";
  const [x1, y1] = anchorPoint(src, fromSide, edge.fromOffset ?? 0.5);
  const [x2, y2] = anchorPoint(dst, toSide, edge.toOffset ?? 0.5);

  let cx1 = x1;
  let cy1 = y1;
  let cx2 = x2;
  let cy2 = y2;

  if (edge.customControls) {
    [cx1, cy1, cx2, cy2] = edge.customControls;
  } else if (edge.bendY !== undefined) {
    cx1 = x1 + 36;
    cy1 = edge.bendY;
    cx2 = x2 - 36;
    cy2 = edge.bendY;
  } else {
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
  }

  const cubic: CubicPoints = { x1, y1, cx1, cy1, cx2, cy2, x2, y2 };
  const d = `M ${x1} ${y1} C ${cx1} ${cy1}, ${cx2} ${cy2}, ${x2} ${y2}`;

  let [lx, ly] = evalCubicAt(cubic, 0.5);
  if (edge.labelPos) {
    [lx, ly] = edge.labelPos;
  } else if (edge.bendY !== undefined) {
    lx = (x1 + x2) / 2;
    ly = edge.bendY - 8;
  } else {
    const dx = Math.abs(x2 - x1);
    const dy = Math.abs(y2 - y1);
    const isShortHorizontal =
      ((fromSide === "right" && toSide === "left") || (fromSide === "left" && toSide === "right")) &&
      dx < 96 &&
      dy < 24;
    if (isShortHorizontal) {
      ly = Math.min(src.y, dst.y) - 16;
    }
  }

  const pillW = edge.label ? estimatePillWidth(edge.label[locale]) : 0;
  return { edge, d, cubic, lx, ly, pillW, pillH: 20 };
}
