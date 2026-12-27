export type Locale = "zh-CN" | "en-US";
export type LocalizedText = Record<Locale, string>;

export type AtlasViewId = "hub" | "three-party";
export type SwimlaneId = "owner" | "hub" | "codex" | "gate" | "tp_owner" | "tp_claude" | "tp_codex" | "tp_gemini";
export type StageFilter = "all" | 1 | 2 | 3 | 4 | 5 | 6;
export type EdgeKind = "main" | "pass" | "reject" | "feedback";
export type NodeKind = "action" | "decision" | "gate" | "terminal";

export interface StageHeaderPill {
  stage: 1 | 2 | 3 | 4 | 5;
  x: number;
  w: number;
  label: LocalizedText;
}

export interface SubZoneBox {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  borderColor: string;
  titleColor: string;
  title: LocalizedText;
}

export interface SwimlaneDef {
  id: SwimlaneId;
  y: number;
  height: number;
  accent: string;
  bgTint: string;
  borderTint: string;
  badgeBg: string;
  badgeText: string;
  title: LocalizedText;
  subtitle: LocalizedText;
}

export interface StageDef {
  id: StageFilter;
  label: LocalizedText;
}

export interface WorkflowNode {
  id: string;
  lane: SwimlaneId;
  stage: 1 | 2 | 3 | 4 | 5 | 6;
  kind: NodeKind;
  x: number;
  y: number;
  w: number;
  h: number;
  dashed?: boolean;
  model: string;
  effort: string;
  sandbox: string;
  title: LocalizedText;
  subtitle: LocalizedText;
  summary: LocalizedText;
  inputs: Record<Locale, string[]>;
  outputs: Record<Locale, string[]>;
  redlines: Record<Locale, string[]>;
  windowsTips: LocalizedText;
  snippet: string;
}

export interface WorkflowEdge {
  id: string;
  from: string;
  to: string;
  kind: EdgeKind;
  label?: LocalizedText;
  /** Optional custom anchor side override */
  fromSide?: "right" | "bottom" | "top" | "left";
  toSide?: "left" | "top" | "bottom" | "right";
  /** Optional relative position along the anchor side (0..1, default 0.5) */
  fromOffset?: number;
  toOffset?: number;
  /** Optional explicit cubic control points [cx1, cy1, cx2, cy2] */
  customControls?: [number, number, number, number];
  /** Optional explicit label pill center [lx, ly] */
  labelPos?: [number, number];
  /** Optional vertical bend offset for loopbacks */
  bendY?: number;
}

export interface ModelRow {
  role: LocalizedText;
  agent: string;
  model: string;
  effort: string;
  sandbox: string;
  quotaNote: LocalizedText;
}

export interface RedlineRule {
  code: string;
  title: LocalizedText;
  detail: LocalizedText;
}

export const CANVAS_WIDTH = 1648;
export const CANVAS_HEIGHT = 700;

export const SWIMLANES: SwimlaneDef[] = [
  {
    id: "owner",
    y: 16,
    height: 132,
    accent: "#E11D48",
    bgTint: "#FFF1F2",
    borderTint: "#FECDD3",
    badgeBg: "#FFE4E6",
    badgeText: "#BE123C",
    title: { "zh-CN": "负责人 Owner", "en-US": "Owner" },
    subtitle: { "zh-CN": "需求 · 拍板 · 验收", "en-US": "Goals · Approval · Sign-off" },
  },
  {
    id: "hub",
    y: 164,
    height: 176,
    accent: "#2563EB",
    bgTint: "#EFF6FF",
    borderTint: "#BFDBFE",
    badgeBg: "#DBEAFE",
    badgeText: "#1D4ED8",
    title: { "zh-CN": "Antigravity Hub", "en-US": "Antigravity Hub" },
    subtitle: { "zh-CN": "统筹 · 契约 · Track B · 实渲 · 唯一合入", "en-US": "Orchestrator · Contract · Track B · Live Render · Integrator" },
  },
  {
    id: "codex",
    y: 356,
    height: 172,
    accent: "#059669",
    bgTint: "#ECFDF5",
    borderTint: "#A7F3D0",
    badgeBg: "#D1FAE5",
    badgeText: "#047857",
    title: { "zh-CN": "Codex CLI 执行与门禁", "en-US": "Codex CLI Execution & Gate" },
    subtitle: { "zh-CN": "只读盲评 · Track A 开发 · xhigh 唯一终审", "en-US": "Read-only Blind Review · Track A Dev · xhigh Final Gate" },
  },
  {
    id: "gate",
    y: 544,
    height: 140,
    accent: "#D97706",
    bgTint: "#FFFBEB",
    borderTint: "#FDE68A",
    badgeBg: "#FEF3C7",
    badgeText: "#B45309",
    title: { "zh-CN": "质量门禁与闭环", "en-US": "Quality Gate & Loopback" },
    subtitle: { "zh-CN": "P0/P1 裁决 · TDD 回归打回 · 放行收口", "en-US": "P0/P1 Verdict · TDD Loopback · Release Clearance" },
  },
];

export const STAGES: StageDef[] = [
  { id: "all", label: { "zh-CN": "全流程", "en-US": "Full Flow" } },
  { id: 1, label: { "zh-CN": "① 盲评定案", "en-US": "1. Blind Review" } },
  { id: 2, label: { "zh-CN": "② 权属隔离", "en-US": "2. Ownership Lock" } },
  { id: 3, label: { "zh-CN": "③ 双线开发", "en-US": "3. Parallel Build" } },
  { id: 4, label: { "zh-CN": "④ 实渲验收", "en-US": "4. Live Render" } },
  { id: 5, label: { "zh-CN": "⑤ xhigh 终审", "en-US": "5. xhigh Gate" } },
  { id: 6, label: { "zh-CN": "⑥ 零泄漏发布", "en-US": "6. Zero-Leak Publish" } },
];

export const WORKFLOW_NODES: WorkflowNode[] = [
  {
    id: "N01",
    lane: "owner",
    stage: 1,
    kind: "action",
    x: 200,
    y: 44,
    w: 180,
    h: 76,
    model: "Human",
    effort: "—",
    sandbox: "Decision Authority",
    title: { "zh-CN": "① 提出需求与边界", "en-US": "1. Define Goal & Scope" },
    subtitle: { "zh-CN": "目标 · 约束 · 开源/私有口径", "en-US": "Goals · Constraints · Visibility" },
    summary: {
      "zh-CN": "负责人提出业务目标、必须保留/淘汰的能力、仓库公开策略以及不可妥协的安全或成本红线。",
      "en-US": "Owner specifies product outcomes, scope boundaries, public/private visibility, and non-negotiable security or billing guardrails.",
    },
    inputs: {
      "zh-CN": ["业务痛点 / 目标仓库要求", "参考界面或既有系统现状"],
      "en-US": ["Problem statement & target repo requirements", "Reference UI or existing architecture"],
    },
    outputs: {
      "zh-CN": ["明确的需求输入与验收口径"],
      "en-US": ["Clear problem brief and acceptance criteria"],
    },
    redlines: {
      "zh-CN": ["禁止在需求未定案前直接让模型大面积改写代码"],
      "en-US": ["Never start full implementation before scope and contract are agreed"],
    },
    windowsTips: {
      "zh-CN": "直接复制「提示词工坊」里的一句话启动词发给 Antigravity，即可自动拉起整套六阶段流程。",
      "en-US": "Paste the one-line kickoff prompt from Prompt Studio directly into Antigravity to launch all 6 stages.",
    },
    snippet: "请按 Codex × Antigravity 六阶段 Hub 方案推进：先出锁定契约并调 Codex (high, read-only) 做盲评，我拍板后再双线并行开发，最终经全新线程 Codex xhigh 终审 PASS + 零泄漏扫描后再发布。",
  },
  {
    id: "N02",
    lane: "owner",
    stage: 1,
    kind: "decision",
    x: 480,
    y: 44,
    w: 180,
    h: 76,
    model: "Human",
    effort: "—",
    sandbox: "Approval Gate",
    title: { "zh-CN": "负责人拍板定案", "en-US": "Owner Sign-off" },
    subtitle: { "zh-CN": "确认契约 · 裁决重大异议", "en-US": "Approve Contract · Resolve Conflicts" },
    summary: {
      "zh-CN": "在 Hub 吸收完 Codex 盲评意见并补齐边界漏洞后，负责人对架构方案、接口契约和公开范围做最终拍板。",
      "en-US": "After Hub incorporates Codex blind-review findings, Owner signs off on the locked contract, repo visibility, and trade-offs.",
    },
    inputs: {
      "zh-CN": ["合并盲评结论后的 Design Spec", "关键工程取舍清单"],
      "en-US": ["Revised Design Spec after blind review", "Key engineering trade-offs"],
    },
    outputs: {
      "zh-CN": ["锁定版 Contract Lock v1.0 授权"],
      "en-US": ["Approved Contract Lock v1.0"],
    },
    redlines: {
      "zh-CN": ["未获拍板前禁止进入大规模编码、建仓或推远端"],
      "en-US": ["No product scaffolding or publishing prior to explicit sign-off"],
    },
    windowsTips: {
      "zh-CN": "一旦确认拍板，后续 3–5 阶段由 Hub 连续自动推进，无需每步打断人工确认。",
      "en-US": "Once approved, Hub executes Stages 3–5 continuously without interrupting on every step.",
    },
    snippet: "确认方案与锁定契约，按直接推进模式开工，最终跑完 xhigh 终审和零泄漏扫描后再发布。",
  },
  {
    id: "N03",
    lane: "hub",
    stage: 1,
    kind: "action",
    x: 200,
    y: 208,
    w: 180,
    h: 88,
    model: "Antigravity",
    effort: "High",
    sandbox: "Workspace",
    title: { "zh-CN": "拆解需求与锁死契约", "en-US": "Spec & Contract Lock" },
    subtitle: { "zh-CN": "DTO · 错误码 · 幂等与安全红线", "en-US": "DTOs · Error Codes · Guardrails" },
    summary: {
      "zh-CN": "产出带版本号的 Design Spec 与 Interface Contract，明确 REST/SSE 路径、状态码、幂等键、并发冲突码与双语键名。",
      "en-US": "Authors versioned Design Spec and Interface Contract pinning routes, error codes, idempotency, concurrency rules, and i18n keys.",
    },
    inputs: {
      "zh-CN": ["负责人需求目标", "既有代码/约束盘点"],
      "en-US": ["Owner goal brief", "Existing codebase and constraints"],
    },
    outputs: {
      "zh-CN": ["Contract Lock v1.0 文档"],
      "en-US": ["Locked Contract v1.0 document"],
    },
    redlines: {
      "zh-CN": ["禁止口头约定接口，必须落盘可核对的字段与错误码"],
      "en-US": ["Never leave API payloads or error codes implicit"],
    },
    windowsTips: {
      "zh-CN": "内部设计/计划文档放进被 .gitignore 与 .dockerignore 排除的目录，避免误提交进公开仓库。",
      "en-US": "Keep internal working plans in gitignored paths so private scratch notes never enter public commits.",
    },
    snippet: "## Contract Lock v1.0\n- All POST endpoints require X-Hub-Client + same-origin check\n- Machine-readable gate footer: P0_COUNT / P1_COUNT / GATE_VERDICT",
  },
  {
    id: "N05",
    lane: "codex",
    stage: 1,
    kind: "action",
    x: 200,
    y: 398,
    w: 180,
    h: 88,
    model: "gpt-6.3-astra",
    effort: "high",
    sandbox: "read-only",
    title: { "zh-CN": "Codex 独立架构盲评", "en-US": "Codex Blind Spec Review" },
    subtitle: { "zh-CN": "只读 · ≤2轮 · 专抓状态机漏洞", "en-US": "Read-only · ≤2 Rounds · Edge Cases" },
    summary: {
      "zh-CN": "用独立只读线程盲评设计文档，不改一行代码，专查并发竞态、计费重投、跨 origin 凭据泄漏、边界截断等深坑。",
      "en-US": "Independent read-only Codex thread reviews the spec without editing code, surfacing race conditions, security leaks, and boundary bugs.",
    },
    inputs: {
      "zh-CN": ["Contract Lock 草案", "关键架构约束"],
      "en-US": ["Draft Contract Lock", "Core security and runtime constraints"],
    },
    outputs: {
      "zh-CN": ["盲评漏洞清单与修补建议"],
      "en-US": ["Ranked edge-case findings and fixes"],
    },
    redlines: {
      "zh-CN": ["严格 -s read-only，只议不改，最多 2 轮即收敛"],
      "en-US": ["Strictly -s read-only; converge within 2 rounds"],
    },
    windowsTips: {
      "zh-CN": "Windows 下把文档通过 UTF-8 无 BOM 文件经 stdin 管道喂给 codex exec，避免命令行长度截断。",
      "en-US": "On Windows, write UTF-8 no-BOM stdin files and pipe to codex exec to avoid PowerShell quoting limits.",
    },
    snippet: "codex exec --skip-git-repo-check -C . -s read-only --no-subagents -m gpt-6.3-astra --effort high -o blind_review.md -",
  },
  {
    id: "N04",
    lane: "hub",
    stage: 2,
    kind: "action",
    x: 480,
    y: 208,
    w: 180,
    h: 88,
    model: "Antigravity",
    effort: "High",
    sandbox: "Ownership Matrix",
    title: { "zh-CN": "② 划定文件所有权", "en-US": "2. Exclusive Ownership" },
    subtitle: { "zh-CN": "Track A / B 零目录重叠", "en-US": "Zero-Overlap Track A / B Globs" },
    summary: {
      "zh-CN": "开工前将仓库目录切分为互不重叠的两块：Track A 独占前端/容器/CI/文档，Track B 独占后端引擎与数据库，杜绝互相覆盖。",
      "en-US": "Partitions repository globs cleanly before coding: Track A owns web/docker/CI/docs while Track B owns backend/database, eliminating merge collisions.",
    },
    inputs: {
      "zh-CN": ["已拍板的 Contract Lock v1.0"],
      "en-US": ["Approved Contract Lock v1.0"],
    },
    outputs: {
      "zh-CN": ["Track A 与 Track B 独占目录派工单"],
      "en-US": ["Non-overlapping Track A & B dispatch briefs"],
    },
    redlines: {
      "zh-CN": ["禁止两条开发线同时写入同一文件；改契约须先回 Hub 对齐"],
      "en-US": ["Never let two tracks edit the same file; contract edits route through Hub"],
    },
    windowsTips: {
      "zh-CN": "派发单里明确写出「ONLY edit inside web/**; Do NOT touch backend/**」，边界最清晰。",
      "en-US": "State explicit glob allowlists and forbidden directories in every dispatch prompt.",
    },
    snippet: "Track A (Codex high): web/**, docker/**, .github/workflows/**, README*.md\nTrack B (Hub): backend/**, server/**",
  },
  {
    id: "N06",
    lane: "hub",
    stage: 3,
    kind: "action",
    x: 720,
    y: 208,
    w: 180,
    h: 88,
    model: "Antigravity",
    effort: "High",
    sandbox: "Track B Exclusive",
    title: { "zh-CN": "③ Track B 后端与核心", "en-US": "3. Track B Core Build" },
    subtitle: { "zh-CN": "状态机 · 安全隔离 · pytest", "en-US": "State Machine · Security · pytest" },
    summary: {
      "zh-CN": "严格按 TDD（先红后绿）实现核心状态机、数据库/持久化、外部 Provider 隔离与全部后端集成测试。",
      "en-US": "Builds core engine, persistence, provider isolation, and integration tests using strict RED-to-GREEN TDD.",
    },
    inputs: {
      "zh-CN": ["Contract Lock v1.0", "Track B 独占目录清单"],
      "en-US": ["Contract Lock v1.0", "Track B file ownership brief"],
    },
    outputs: {
      "zh-CN": ["通过全量 pytest 的后端模块"],
      "en-US": ["Backend modules passing full pytest suite"],
    },
    redlines: {
      "zh-CN": ["严禁越界修改 Track A 目录；每次交付必须附真实命令退出码 0"],
      "en-US": ["Never edit Track A files; every handoff includes fresh exit-0 test evidence"],
    },
    windowsTips: {
      "zh-CN": "PowerShell 5.1 不支持 &&，串行命令请使用分号并显式检查 $LASTEXITCODE。",
      "en-US": "Windows PowerShell 5.1 lacks &&; separate commands with ; and check $LASTEXITCODE.",
    },
    snippet: "pytest backend/tests -v; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }",
  },
  {
    id: "N07",
    lane: "codex",
    stage: 3,
    kind: "action",
    x: 720,
    y: 398,
    w: 180,
    h: 88,
    model: "gpt-6.3-astra",
    effort: "high",
    sandbox: "workspace-write",
    title: { "zh-CN": "③ Track A 并行开发", "en-US": "3. Track A Codex Dev" },
    subtitle: { "zh-CN": "UI · Docker · CI · Vitest", "en-US": "UI · Docker · CI · Vitest" },
    summary: {
      "zh-CN": "并行派发给本地 Codex (`high`)，独占构建 React/TS 前端、容器与 CI，交付前必须自检 typecheck / vitest / vite build 全部退出 0。",
      "en-US": "Dispatched in parallel to local Codex (high) to build React/TS UI, Docker, and CI, verifying typecheck, vitest, and build all exit 0.",
    },
    inputs: {
      "zh-CN": ["Contract Lock v1.0", "Track A 独占派工单"],
      "en-US": ["Contract Lock v1.0", "Track A exclusive brief"],
    },
    outputs: {
      "zh-CN": ["零报错编译产物 + 单元测试全绿报告"],
      "en-US": ["Compiled production bundle + passing Vitest suite"],
    },
    redlines: {
      "zh-CN": ["日常开发统一用 high 档省额度，不浪费 xhigh；严禁碰 Track B 目录"],
      "en-US": ["Use high effort for feature work to conserve xhigh quota; stay strictly inside Track A globs"],
    },
    windowsTips: {
      "zh-CN": "通过本地伴随服务或 UTF-8 临时文件管道调用 --approve-for-me，避免交互卡住。",
      "en-US": "Invoke via UTF-8 stdin pipe with --approve-for-me for clean non-interactive execution.",
    },
    snippet: "codex exec --skip-git-repo-check -C . -m gpt-6.3-astra --effort high --approve-for-me -o track_a_report.md -",
  },
  {
    id: "N08",
    lane: "hub",
    stage: 4,
    kind: "action",
    x: 990,
    y: 208,
    w: 185,
    h: 88,
    model: "Antigravity",
    effort: "Playwright",
    sandbox: "Live Local Server",
    title: { "zh-CN": "④ 真实联调与页面实渲", "en-US": "4. Live Render Check" },
    subtitle: { "zh-CN": "1600×1000 & 390×844 截图", "en-US": "Desktop & Mobile Screenshots" },
    summary: {
      "zh-CN": "拉起真实单端口后端托管编译后的 web/dist，用 Playwright 验证桌面端与移动端零 console/page/network 报错、无横向溢出并留存高清实渲图。",
      "en-US": "Boots real single-port server hosting built web/dist, running Playwright across desktop and mobile to assert zero errors/overflow and capture screenshots.",
    },
    inputs: {
      "zh-CN": ["Track A web/dist", "Track B 真实服务"],
      "en-US": ["Built web/dist", "Live backend server"],
    },
    outputs: {
      "zh-CN": ["零报错实渲验证报告", "4 张高清实渲截图 (-i 证据)"],
      "en-US": ["Zero-error Playwright report", "High-res screenshots for Gate -i"],
    },
    redlines: {
      "zh-CN": ["严禁拿单测绿冒充页面可用；含 SSE 长连接时用 domcontentloaded 替代 networkidle"],
      "en-US": ["Never substitute unit tests for live rendering; use domcontentloaded when SSE streams stay open"],
    },
    windowsTips: {
      "zh-CN": "截图保存到 docs/images/，既作为 Codex 终审 -i 视觉证据，也直接用于 GitHub README 展示。",
      "en-US": "Save captures to docs/images/ to serve double duty as Final Gate visual evidence and README screenshots.",
    },
    snippet: "Playwright assertions: pageErrors.length === 0 && consoleErrors.length === 0 && scrollWidth <= clientWidth",
  },
  {
    id: "N09",
    lane: "codex",
    stage: 5,
    kind: "gate",
    x: 990,
    y: 398,
    w: 195,
    h: 92,
    model: "gpt-6.3-astra",
    effort: "xhigh",
    sandbox: "read-only (Fresh)",
    title: { "zh-CN": "⑤ 全新线程 xhigh 终审", "en-US": "5. Fresh xhigh Final Gate" },
    subtitle: { "zh-CN": "唯一代码门禁 · 源码包 + -i 实渲图", "en-US": "Sole Code Gate · Bundle + -i Images" },
    summary: {
      "zh-CN": "新开完全独立的 Codex xhigh 只读线程，一次性喂入全量核心源码包与全部实渲截图，专门构造安全/计费/隐私/并发反例。",
      "en-US": "Spawns a brand-new read-only Codex xhigh thread fed the full source bundle plus live screenshots (-i) to hunt P0/P1 counterexamples.",
    },
    inputs: {
      "zh-CN": ["全量核心源码 stdin 打包", "实渲截图 (-i)"],
      "en-US": ["Complete stdin source bundle", "Live rendered screenshots (-i)"],
    },
    outputs: {
      "zh-CN": ["结构化终审报告 (P0/P1/Visual)", "GATE_VERDICT: PASS | FAIL"],
      "en-US": ["Structured audit report", "GATE_VERDICT: PASS | FAIL"],
    },
    redlines: {
      "zh-CN": ["绝不复用开发线程自审；源码包超限必须 413 拒发，禁止静默截断造成假 PASS"],
      "en-US": ["Never reuse a dev thread for final review; fail closed on bundle overflow rather than truncating"],
    },
    windowsTips: {
      "zh-CN": "Windows -s read-only 下子 Shell 可能报错，用 bundle_gate.py 将源码打成单文件经 stdin 喂入即可零报错深审！",
      "en-US": "Windows read-only sandboxes block nested shells; pipe bundle_gate.py output through stdin for rock-solid full-tree audits.",
    },
    snippet: "# PowerShell 5.1 (unique temp bundle + fail-closed exit guard):\n.\\scripts\\dispatch-codex.ps1 -Workspace . -Mode final_gate -Model gpt-6.3-astra -Effort xhigh -Screenshots \"docs/images/workflow-atlas.png\"\n# macOS / Linux:\n./scripts/dispatch-codex.sh . final_gate gpt-6.3-astra xhigh \"server/**/*.py,web/src/**/*.ts,web/src/**/*.tsx\" \"\" \"docs/images/workflow-atlas.png\"",
  },
  {
    id: "N10",
    lane: "gate",
    stage: 5,
    kind: "decision",
    x: 995,
    y: 576,
    w: 185,
    h: 76,
    model: "Gate Parser",
    effort: "Strict",
    sandbox: "Fail-Closed",
    title: { "zh-CN": "P0/P1 唯一门禁裁决", "en-US": "P0/P1 Verdict Gate" },
    subtitle: { "zh-CN": "0 P0 / 0 P1 且 PASS 才放行", "en-US": "Pass ONLY on 0 P0 & 0 P1" },
    summary: {
      "zh-CN": "自动解析终审报告尾部的 P0_COUNT、P1_COUNT 与 GATE_VERDICT；缺少裁决行按 INVALID 阻断，出现任何 P0 或 P1 必须打回。",
      "en-US": "Parses P0_COUNT, P1_COUNT, and GATE_VERDICT; classifies missing verdicts as INVALID and blocks release on any P0 or P1.",
    },
    inputs: {
      "zh-CN": ["gate_report.md"],
      "en-US": ["gate_report.md"],
    },
    outputs: {
      "zh-CN": ["PASS 放行 / FAIL 打回清单"],
      "en-US": ["PASS clearance or FAIL loopback list"],
    },
    redlines: {
      "zh-CN": ["严禁无视或口头豁免未修复的 P0/P1；缺裁决行绝不视为通过"],
      "en-US": ["Never waive unaddressed P0/P1 blockers; missing verdict is strictly fail-closed"],
    },
    windowsTips: {
      "zh-CN": "在提示词末尾固定要求输出 P0_COUNT / P1_COUNT / GATE_VERDICT 三行，解析准确率 100%。",
      "en-US": "Mandate exact P0_COUNT / P1_COUNT / GATE_VERDICT footer lines for 100% deterministic parsing.",
    },
    snippet: "P0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS",
  },
  {
    id: "N11",
    lane: "gate",
    stage: 5,
    kind: "action",
    x: 695,
    y: 576,
    w: 185,
    h: 76,
    model: "Track A / B",
    effort: "TDD Fix",
    sandbox: "By Ownership",
    title: { "zh-CN": "打回修复 & 3轮止损", "en-US": "Loopback & R3 Stop-Loss" },
    subtitle: { "zh-CN": "TDD 复现修复 · 第3轮交负责人拍板", "en-US": "TDD Repro → Fix · R3 Owner Escalation" },
    summary: {
      "zh-CN": "按目录归属把 P0/P1 精准打回原开发线并补齐自动化回归测试；同一条线打回满 3 轮仍未收敛时触发止损，双方各交独立推荐给负责人拍板。",
      "en-US": "Routes P0/P1 findings back to the owning track with mandatory TDD regression tests; hitting Round 3 without convergence triggers stop-loss with dual independent recommendations to the Owner.",
    },
    inputs: {
      "zh-CN": ["FAIL 终审报告与精确反例"],
      "en-US": ["FAIL gate report and exact counterexamples"],
    },
    outputs: {
      "zh-CN": ["修复代码 + 新增回归测试全绿"],
      "en-US": ["Fixes + green TDD regression suite"],
    },
    redlines: {
      "zh-CN": ["禁止只改代码不补回归测试；修复后须开新一轮独立 xhigh 复审"],
      "en-US": ["No fix without a reproducing test; always re-verify in a brand-new xhigh thread"],
    },
    windowsTips: {
      "zh-CN": "按轮次将回归测试归组（如 test_r1..test_r4），防止历史修复在后续迭代回退。",
      "en-US": "Group regression tests by gate round so solved counterexamples can never silently regress.",
    },
    snippet: "# Every P0/P1 counterexample becomes a permanent automated test before re-running xhigh Gate",
  },
  {
    id: "N12",
    lane: "hub",
    stage: 6,
    kind: "action",
    x: 1230,
    y: 208,
    w: 165,
    h: 88,
    model: "Antigravity",
    effort: "Automated",
    sandbox: "Pre-Commit Guard",
    title: { "zh-CN": "⑥ 敏感信息零泄漏扫描", "en-US": "6. Zero-Leak Scan" },
    subtitle: { "zh-CN": "密钥 · 域名 · IP · .gitignore", "en-US": "Keys · IPs · Webhooks · Ignore" },
    summary: {
      "zh-CN": "在 Git 提交前自动扫描全部公开跟踪文件，核验 API Key、私网 IP、个人域名、Webhook 与私钥零命中，确认 .gitignore 排除运行产物。",
      "en-US": "Scans every tracked public file for API keys, private IPs, personal domains, webhooks, and PEM keys, confirming .gitignore coverage.",
    },
    inputs: {
      "zh-CN": ["已过审的全量代码与文档"],
      "en-US": ["Gate-cleared source and docs"],
    },
    outputs: {
      "zh-CN": ["0 hits 零泄漏扫描证明"],
      "en-US": ["Verified 0-hit secret scan report"],
    },
    redlines: {
      "zh-CN": ["命中数 > 0 严禁 git commit 或 push；内部计划目录必须排除"],
      "en-US": ["Block commit/push if hits > 0; exclude internal scratch/plan directories"],
    },
    windowsTips: {
      "zh-CN": "可直接运行 python scripts/secret_scan.py . 或在「本地控制台」一键点击扫描。",
      "en-US": "Run python scripts/secret_scan.py . or click Secret Scan inside Local Console.",
    },
    snippet: "python scripts/secret_scan.py .",
  },
  {
    id: "N13",
    lane: "hub",
    stage: 6,
    kind: "action",
    x: 1455,
    y: 208,
    w: 165,
    h: 88,
    model: "Integrator",
    effort: "Controlled",
    sandbox: "Sole Publisher",
    title: { "zh-CN": "统一合入与推 GitHub", "en-US": "Publish & GitHub Pages" },
    subtitle: { "zh-CN": "main · v1.0.0 · Pages 线上核验", "en-US": "main · v1.0.0 · Live Pages Check" },
    summary: {
      "zh-CN": "由唯一 Integrator 执行 git 提交、推送 main 与 v1.0.0 标签、开启 GitHub Pages Actions 部署并实测线上仓库与网页访问。",
      "en-US": "Sole Integrator commits cleanly to main, pushes v1.0.0 tag, enables GitHub Pages workflow, and verifies live repo & site rendering.",
    },
    inputs: {
      "zh-CN": ["GATE_VERDICT: PASS + 0 hits 扫描结果"],
      "en-US": ["GATE_VERDICT: PASS + 0-hit scan"],
    },
    outputs: {
      "zh-CN": ["公开 GitHub 仓库 + 在线 Pages 网址"],
      "en-US": ["Live public GitHub repo + Pages URL"],
    },
    redlines: {
      "zh-CN": ["仅在门禁全通过后由唯一合入者发布，禁止多线各自强推"],
      "en-US": ["Single Integrator publishes only after all gates pass; never force-push from worker tracks"],
    },
    windowsTips: {
      "zh-CN": "先用 gh auth status 确认账号已登录，再执行 gh repo create --public --source=. --push。",
      "en-US": "Verify gh auth status first, then create and push cleanly with gh repo create --public --source=. --push.",
    },
    snippet: "gh repo create codex-antigravity-hub --public --source=. --remote=origin --push\ngit tag -a v1.0.0 -m 'v1.0.0' && git push origin v1.0.0",
  },
  {
    id: "N14",
    lane: "owner",
    stage: 6,
    kind: "terminal",
    x: 1445,
    y: 44,
    w: 175,
    h: 76,
    model: "Human",
    effort: "—",
    sandbox: "Final Delivery",
    title: { "zh-CN": "收到中文交付与复盘", "en-US": "Final Delivery & Playbook" },
    subtitle: { "zh-CN": "实测数据 · 线上链接 · 复用手册", "en-US": "Verified Metrics · Live URLs · Guide" },
    summary: {
      "zh-CN": "负责人收到带真实测试数字、线上 GitHub 仓库与 Pages 链接、一键启动命令与经验复盘的完整中文交付汇报。",
      "en-US": "Owner receives concise delivery report with verified test counts, live GitHub/Pages URLs, quickstart commands, and reusable learnings.",
    },
    inputs: {
      "zh-CN": ["线上核验截图与测试汇总"],
      "en-US": ["Live verification proof and test summary"],
    },
    outputs: {
      "zh-CN": ["验收归档与可复用资产"],
      "en-US": ["Accepted release and reusable workflow toolkit"],
    },
    redlines: {
      "zh-CN": ["所有完成声明必须附带本轮真实命令输出，杜绝凭印象宣称通过"],
      "en-US": ["Every completion claim must cite fresh command output from the final state"],
    },
    windowsTips: {
      "zh-CN": "今后任何新项目只需一句「按 codex-antigravity-hub 方案协作」即可完整复用。",
      "en-US": "Reuse across future projects by installing skills/codex-antigravity-hub/SKILL.md.",
    },
    snippet: "✅ Tests PASS · 0 P0/P1 · 0 Secret Leaks · Live on GitHub Pages!",
  },
];

export const WORKFLOW_EDGES: WorkflowEdge[] = [
  { id: "E01", from: "N01", to: "N03", kind: "main", fromSide: "bottom", toSide: "top", label: { "zh-CN": "需求输入", "en-US": "Brief" } },
  { id: "E02", from: "N03", to: "N05", kind: "feedback", fromSide: "bottom", toSide: "top", label: { "zh-CN": "投喂盲评", "en-US": "Blind Review" } },
  { id: "E03", from: "N05", to: "N02", kind: "feedback", fromSide: "right", toSide: "left", label: { "zh-CN": "对账结论", "en-US": "Findings" } },
  { id: "E04", from: "N02", to: "N04", kind: "pass", fromSide: "bottom", toSide: "top", label: { "zh-CN": "拍板授权", "en-US": "Approved" } },
  { id: "E05", from: "N04", to: "N06", kind: "main", fromSide: "right", toSide: "left", label: { "zh-CN": "Track B", "en-US": "Track B" } },
  { id: "E06", from: "N04", to: "N07", kind: "main", fromSide: "bottom", toSide: "left", label: { "zh-CN": "Track A", "en-US": "Track A" } },
  { id: "E07", from: "N06", to: "N08", kind: "main", fromSide: "right", toSide: "left" },
  {
    id: "E08",
    from: "N07",
    to: "N08",
    kind: "main",
    fromSide: "right",
    toSide: "bottom",
    toOffset: 0.28,
    customControls: [942, 442, 942, 336],
  },
  { id: "E09", from: "N08", to: "N09", kind: "main", fromSide: "bottom", toSide: "top", label: { "zh-CN": "全量源码 + 实渲图", "en-US": "Bundle + -i" } },
  { id: "E10", from: "N09", to: "N10", kind: "main", fromSide: "bottom", toSide: "top", label: { "zh-CN": "裁决", "en-US": "Verdict" } },
  { id: "E11", from: "N10", to: "N11", kind: "reject", fromSide: "left", toSide: "right", label: { "zh-CN": "P0/P1 打回", "en-US": "P0/P1 Fail" }, labelPos: [938, 614] },
  {
    id: "E12",
    from: "N11",
    to: "N07",
    kind: "reject",
    fromSide: "top",
    fromOffset: 0.38,
    toSide: "bottom",
    toOffset: 0.25,
    label: { "zh-CN": "回归修复", "en-US": "TDD Fix" },
    labelPos: [765, 532],
  },
  {
    id: "E13",
    from: "N11",
    to: "N09",
    kind: "feedback",
    fromSide: "top",
    fromOffset: 0.85,
    toSide: "left",
    toOffset: 0.65,
    customControls: [852, 514, 932, 468],
    label: { "zh-CN": "新线程复审", "en-US": "Fresh Re-Gate" },
    labelPos: [918, 524],
  },
  { id: "E14", from: "N10", to: "N12", kind: "pass", fromSide: "right", toSide: "bottom", label: { "zh-CN": "PASS 放行", "en-US": "PASS" } },
  { id: "E15", from: "N12", to: "N13", kind: "pass", fromSide: "right", toSide: "left", label: { "zh-CN": "0 泄漏", "en-US": "0 Leaks" } },
  { id: "E16", from: "N13", to: "N14", kind: "pass", fromSide: "top", toSide: "bottom", label: { "zh-CN": "上线交付", "en-US": "Published" } },
];

export const MODEL_MATRIX: ModelRow[] = [
  {
    role: { "zh-CN": "Hub 统筹大脑 / Track B / 唯一合入者", "en-US": "Hub Orchestrator / Track B / Integrator" },
    agent: "Antigravity",
    model: "Primary High-Reasoning",
    effort: "High",
    sandbox: "Workspace + Playwright",
    quotaNote: { "zh-CN": "主导需求、契约、后端核心、真实联调与发布收口", "en-US": "Owns contract, core backend, live render checks, and final release" },
  },
  {
    role: { "zh-CN": "架构盲评讨论线", "en-US": "Architecture Blind Review" },
    agent: "Codex CLI",
    model: "gpt-6.3-astra",
    effort: "high",
    sandbox: "read-only (--no-subagents)",
    quotaNote: { "zh-CN": "≤2 轮只读评审，只抓漏洞不写代码，高性价比", "en-US": "≤2 read-only rounds finding spec flaws at moderate quota cost" },
  },
  {
    role: { "zh-CN": "Track A 并行开发线", "en-US": "Track A Parallel Dev" },
    agent: "Codex CLI",
    model: "gpt-6.3-astra",
    effort: "high",
    sandbox: "workspace-write (--approve-for-me)",
    quotaNote: { "zh-CN": "独占前端/容器/CI/文档，用 high 档保留 xhigh 额度", "en-US": "Exclusive web/docker/CI/docs track; uses high effort to save xhigh quota" },
  },
  {
    role: { "zh-CN": "唯一代码终审门禁 (Final Gate)", "en-US": "Sole Final Code & Visual Gate" },
    agent: "Codex CLI (Fresh Thread)",
    model: "gpt-6.3-astra",
    effort: "xhigh",
    sandbox: "read-only (--no-subagents + -i)",
    quotaNote: { "zh-CN": "把最强 xhigh 推理集中用在最终抓 P0/P1 反例的刀刃上", "en-US": "Focuses maximum xhigh reasoning exclusively on release-blocking P0/P1 audits" },
  },
  {
    role: { "zh-CN": "页面实渲与零泄漏守护", "en-US": "Live Render & Zero-Leak Guard" },
    agent: "Playwright + Python Stdlib",
    model: "Deterministic",
    effort: "Zero-Token",
    sandbox: "Local 127.0.0.1",
    quotaNote: { "zh-CN": "零 Token 消耗的硬断言：控制台 0 错、布局 0 溢出、密钥 0 命中", "en-US": "Zero-token deterministic assertions: 0 errors, 0 overflow, 0 secret hits" },
  },
];

export const HARD_REDLINES: RedlineRule[] = [
  {
    code: "R1",
    title: { "zh-CN": "严禁同线程自审", "en-US": "Never Self-Review in a Dev Thread" },
    detail: {
      "zh-CN": "终审门禁必须新开独立只读线程，与开发上下文彻底隔离，避免惯性盲区。",
      "en-US": "Final Gate MUST run in a brand-new read-only thread detached from authoring context.",
    },
  },
  {
    code: "R2",
    title: { "zh-CN": "文件所有权零重叠", "en-US": "Strict Zero-Overlap Ownership" },
    detail: {
      "zh-CN": "Track A 与 Track B 独占各自目录，禁止并发写入同一文件；契约变更先回 Hub 对齐。",
      "en-US": "Track A and Track B own disjoint directories; contract changes synchronize through Hub first.",
    },
  },
  {
    code: "R3",
    title: { "zh-CN": "缺裁决或超限一律阻断 (Fail-Closed)", "en-US": "Fail-Closed on Overflow or Missing Verdict" },
    detail: {
      "zh-CN": "Final Gate 源码包超限返回 413 拒发，报告缺少 GATE_VERDICT 判为 INVALID，绝不放水。",
      "en-US": "Reject oversized gate bundles with 413 and classify missing GATE_VERDICT as INVALID.",
    },
  },
  {
    code: "R4",
    title: { "zh-CN": "先补回归测试再复审", "en-US": "Reproducing Regression Test Before Re-Gate" },
    detail: {
      "zh-CN": "每一条 P0/P1 打回都必须先写复现反例的自动化测试（RED→GREEN），再跑全量套件。",
      "en-US": "Every P0/P1 loopback requires a reproducing test (RED→GREEN) plus a full green suite.",
    },
  },
  {
    code: "R5",
    title: { "zh-CN": "本地伴随服务强安全边界", "en-US": "Hard Security Boundary on Local Companion" },
    detail: {
      "zh-CN": "默认仅监听 127.0.0.1，全 POST 校验同源 Origin + X-Hub-Client，禁止 shell=True，发版前零泄漏扫描。",
      "en-US": "Bind 127.0.0.1 by default, enforce Origin + X-Hub-Client on POST, forbid shell=True, and scan for secrets before release.",
    },
  },
  {
    code: "R6",
    title: { "zh-CN": "3 轮打回止损与双推荐裁决", "en-US": "3-Round Stop-Loss & Dual Recommendation" },
    detail: {
      "zh-CN": "按线计数：P0/P1 打回原编写者修复；第 3 轮仍未过审时强制止损，由编写方与审查方各提独立推荐方案交负责人拍板，杜绝无限循环。",
      "en-US": "Counted per track: P0/P1 findings route back to the original author; if Round 3 still fails to converge, trigger stop-loss and submit dual independent recommendations to the Owner.",
    },
  },
];

// =============================================================================
// View 2: Claude Code · Codex · Gemini Three-Party Workflow & Model/Effort Map
// =============================================================================

export const THREE_PARTY_CANVAS_WIDTH = 1660;
export const THREE_PARTY_CANVAS_HEIGHT = 824;

export const THREE_PARTY_STAGE_HEADERS: StageHeaderPill[] = [
  { stage: 1, x: 205, w: 220, label: { "zh-CN": "阶段 ① 入口接件与查证", "en-US": "Stage 1 · Intake & Research" } },
  { stage: 2, x: 495, w: 220, label: { "zh-CN": "阶段 ② 两方 / 三方讨论", "en-US": "Stage 2 · 2/3-Party Debate" } },
  { stage: 3, x: 785, w: 220, label: { "zh-CN": "阶段 ③ 三方并行开发", "en-US": "Stage 3 · Parallel Dev" } },
  { stage: 4, x: 1075, w: 220, label: { "zh-CN": "阶段 ④ 三线审查与终审合流", "en-US": "Stage 4 · Tri-Review & Gate" } },
  { stage: 5, x: 1370, w: 235, label: { "zh-CN": "阶段 ⑤ 受控合入 & 批次点名", "en-US": "Stage 5 · Landing & Spot-Check" } },
];

export const THREE_PARTY_SWIMLANES: SwimlaneDef[] = [
  {
    id: "tp_owner",
    y: 52,
    height: 112,
    accent: "#334155",
    bgTint: "#F8FAFC",
    borderTint: "#CBD5E1",
    badgeBg: "#E2E8F0",
    badgeText: "#1E293B",
    title: { "zh-CN": "负责人", "en-US": "Owner" },
    subtitle: { "zh-CN": "Owner 拍板 / 验收", "en-US": "Approval & Acceptance" },
  },
  {
    id: "tp_claude",
    y: 178,
    height: 204,
    accent: "#2563EB",
    bgTint: "#EFF6FF",
    borderTint: "#BFDBFE",
    badgeBg: "#DBEAFE",
    badgeText: "#1D4ED8",
    title: { "zh-CN": "Claude Code", "en-US": "Claude Code" },
    subtitle: { "zh-CN": "工作站本机 · 统筹 / 开发 / 页面实渲 / 唯一合入", "en-US": "Workstation · Hub / Dev / Visual QA / Sole Integrator" },
  },
  {
    id: "tp_codex",
    y: 396,
    height: 176,
    accent: "#059669",
    bgTint: "#ECFDF5",
    borderTint: "#A7F3D0",
    badgeBg: "#D1FAE5",
    badgeText: "#047857",
    title: { "zh-CN": "Codex", "en-US": "Codex CLI" },
    subtitle: { "zh-CN": "工作站本机 · 研究 / 讨论 / 开发 / 唯一代码门禁", "en-US": "Workstation · Research / Debate / Dev / Sole Code Gate" },
  },
  {
    id: "tp_gemini",
    y: 586,
    height: 222,
    accent: "#B45309",
    bgTint: "#FFFBEB",
    borderTint: "#FDE68A",
    badgeBg: "#FEF3C7",
    badgeText: "#92400E",
    title: { "zh-CN": "Gemini (Antigravity)", "en-US": "Gemini (Antigravity)" },
    subtitle: { "zh-CN": "全场景统一 Neon High · 本机参谋 + 副机 SSH 执行", "en-US": "Unified Neon High · Local Advisory + SSH Execution" },
  },
];

export const THREE_PARTY_SUBZONES: SubZoneBox[] = [
  {
    id: "sz_local_agy",
    x: 196,
    y: 598,
    w: 528,
    h: 142,
    borderColor: "#F59E0B",
    titleColor: "#92400E",
    title: {
      "zh-CN": "工作站本机（仅两类：参谋线 & 三方讨论）",
      "en-US": "Workstation Local (Advisory & 3-Party Debate Only)",
    },
  },
  {
    id: "sz_ssh_agy",
    x: 774,
    y: 598,
    w: 842,
    h: 142,
    borderColor: "#D97706",
    titleColor: "#92400E",
    title: {
      "zh-CN": "副机执行（ssh remote-agy · 开发 / 文案终审 / 体验审查）",
      "en-US": "Secondary Host (ssh remote-agy · Dev / Copy / UX Audit)",
    },
  },
];

export const THREE_PARTY_STAGES: StageDef[] = [
  { id: "all", label: { "zh-CN": "全部三方视图", "en-US": "All Three-Party" } },
  { id: 1, label: { "zh-CN": "① 接件与查证", "en-US": "1. Intake & Research" } },
  { id: 2, label: { "zh-CN": "② 两方/三方讨论", "en-US": "2. 2/3-Party Debate" } },
  { id: 3, label: { "zh-CN": "③ 三方并行开发", "en-US": "3. Parallel Dev" } },
  { id: 4, label: { "zh-CN": "④ 三线审查合流", "en-US": "4. Tri-Review & Gate" } },
  { id: 5, label: { "zh-CN": "⑤ 合入与点名抽查", "en-US": "5. Landing & Audit" } },
];

export const THREE_PARTY_NODES: WorkflowNode[] = [
  {
    id: "T01",
    lane: "tp_owner",
    stage: 1,
    kind: "action",
    x: 210,
    y: 68,
    w: 210,
    h: 80,
    model: "Human",
    effort: "—",
    sandbox: "Owner Authority",
    title: { "zh-CN": "提出需求 / 拍板", "en-US": "Submit Goal / Approve" },
    subtitle: { "zh-CN": "直达 Hub 或经 Gemini 参谋", "en-US": "Direct to Hub or via Gemini Advisor" },
    summary: {
      "zh-CN": "负责人提出业务需求或边界要求，可直接发给 Claude Hub 统筹，也可先找本机只读 Gemini 参谋梳理后再转交。",
      "en-US": "Owner defines goals and constraints directly to Claude Hub or refines them first with the local read-only Gemini Advisor.",
    },
    inputs: { "zh-CN": ["业务目标与交付口径"], "en-US": ["Product goals and constraints"] },
    outputs: { "zh-CN": ["正式立项单或只读咨询任务"], "en-US": ["Formal intake brief or advisory request"] },
    redlines: { "zh-CN": ["未拍板保留权事项前禁止越权改动主干"], "en-US": ["Never bypass owner sign-off on reserved decisions"] },
    windowsTips: { "zh-CN": "明确指定是否需要触发三方盲评，避免简单任务过度开会消耗额度。", "en-US": "State clearly whether 3-party blind evaluation is needed to keep token spend focused." },
    snippet: "主题立项：请 Claude Hub 领件核验，高风险改动先派 Codex 研究线查证再进入三方讨论。",
  },
  {
    id: "T02",
    lane: "tp_owner",
    stage: 2,
    kind: "decision",
    x: 500,
    y: 68,
    w: 210,
    h: 80,
    model: "Human",
    effort: "—",
    sandbox: "Arbitration Gate",
    title: { "zh-CN": "负责人裁决 / 保留权", "en-US": "Owner Arbitration" },
    subtitle: { "zh-CN": "未共识 · 整改审批 · 第3轮拍板", "en-US": "Dispute · Scope Change · R3 Ruling" },
    summary: {
      "zh-CN": "当两方/三方讨论未达共识、涉及高危保留权，或审查线打回满 3 轮触发止损时，由负责人依据双方独立推荐拍板。",
      "en-US": "Invoked whenever multi-party debate deadlocks, reserved guardrails are touched, or a track hits the Round-3 stop-loss limit.",
    },
    inputs: { "zh-CN": ["双方独立推荐方案与证据链"], "en-US": ["Dual independent recommendations and evidence"] },
    outputs: { "zh-CN": ["一次授权贯通全链的裁决结论"], "en-US": ["Binding authorization unblocking downstream tracks"] },
    redlines: { "zh-CN": ["第 3 轮打回禁止继续私下循环，必须升级裁决"], "en-US": ["Never loop silently past Round 3; escalate with dual proposals"] },
    windowsTips: { "zh-CN": "裁决只需一次拍板即可贯通后续开发、审查与合入链路。", "en-US": "One explicit owner ruling unlocks the entire downstream build and landing pipeline." },
    snippet: "【负责人拍板】采纳方案 A，授权按锁定契约并行开发并走 Codex 唯一门禁终审。",
  },
  {
    id: "T03",
    lane: "tp_owner",
    stage: 5,
    kind: "terminal",
    x: 1375,
    y: 68,
    w: 225,
    h: 80,
    model: "Human",
    effort: "—",
    sandbox: "Final Acceptance",
    title: { "zh-CN": "收到中文汇报 & 批次提醒", "en-US": "Chinese Report & Batch Notice" },
    subtitle: { "zh-CN": "功能名表 · E2E / 体验 / 抽查提醒", "en-US": "Deliverables · E2E / UX / Spot-Check" },
    summary: {
      "zh-CN": "合入完成后收到带功能名表、测试结果、双机追平状态及可选点名抽查入口的中文终点汇报。",
      "en-US": "Receives final delivery report with landed features, fresh verification evidence, sync status, and on-demand audit triggers.",
    },
    inputs: { "zh-CN": ["Integrator [Landed] 回执"], "en-US": ["Integrator [Landed] receipt"] },
    outputs: { "zh-CN": ["验收归档或按需发起点名抽查"], "en-US": ["Accepted milestone or optional spot-check"] },
    redlines: { "zh-CN": ["汇报须列出真实命令退出码与线上实测链接"], "en-US": ["Reports must cite fresh command exit codes and live URLs"] },
    windowsTips: { "zh-CN": "按批次点名触发跨模型抽查或副机体验审查，不阻断日常主干合入。", "en-US": "Trigger cross-model spot-checks or UX walkthroughs per batch without blocking landing." },
    snippet: "[Landed] main + v1.0.0 已同步，CI 全绿，可随时点名触发跨模型或体验抽查。",
  },
  {
    id: "T04",
    lane: "tp_claude",
    stage: 1,
    kind: "action",
    x: 210,
    y: 220,
    w: 210,
    h: 96,
    model: "Opus 5.5",
    effort: "high",
    sandbox: "Workstation Hub",
    title: { "zh-CN": "Claude Hub (主题统筹)", "en-US": "Claude Hub (Orchestrator)" },
    subtitle: { "zh-CN": "一主题一会话 · 派单 · 裁决 P2", "en-US": "One Thread/Topic · Dispatch · P2 Ruling" },
    summary: {
      "zh-CN": "整个协作的唯一主题统筹大脑：负责领件核验原话、决策路由、派发查证与开发任务、裁决低风险 P2，并编排终审收口。",
      "en-US": "Single topic orchestrator responsible for intake verification, routing, explicit-model dispatching, P2 triage, and release coordination.",
    },
    inputs: { "zh-CN": ["负责人原话或 Gemini 转交单"], "en-US": ["Owner prompt or Gemini handoff ticket"] },
    outputs: { "zh-CN": ["任务书 + 显式模型档位 + 权属边界"], "en-US": ["Task briefs with explicit model/effort & ownership"] },
    redlines: { "zh-CN": ["一主题一桌面会话；核验真交付 HEAD/退出码，严防越界改动"], "en-US": ["One session per topic; verify HEAD/exit codes and zero ownership drift"] },
    windowsTips: { "zh-CN": "仅在必要时升级三方讨论；低风险整改包可一次决断贯通执行。", "en-US": "Bundle low-risk fixes into one decision packet instead of interrupting repeatedly." },
    snippet: "Claude Hub (Opus 5.5 · high): 领件核验 -> 派单查证 -> 锁契约 -> 编排终审。",
  },
  {
    id: "T05",
    lane: "tp_claude",
    stage: 2,
    kind: "action",
    x: 500,
    y: 220,
    w: 210,
    h: 96,
    model: "Opus 5.5 / Fable 5.2",
    effort: "high",
    sandbox: "Blind Eval (SHA-256)",
    title: { "zh-CN": "Claude 独立参评 (三方)", "en-US": "Claude Blind Evaluator" },
    subtitle: { "zh-CN": "禁自动记忆 · 拆封前锁 SHA-256", "en-US": "No Auto-Memory · SHA-256 Sealed" },
    summary: {
      "zh-CN": "在三方盲评中提交完全独立的架构评审结论；禁用自动记忆，并在拆封对账前先锁定三方文稿 SHA-256 防止互相锚定。",
      "en-US": "Produces an independent design critique during 3-party blind review with auto-memory disabled and pre-reveal SHA-256 hashes.",
    },
    inputs: { "zh-CN": ["同份锁定需求与查证证据"], "en-US": ["Identical frozen spec and research evidence"] },
    outputs: { "zh-CN": ["带摘要校验的独立盲评结论"], "en-US": ["SHA-256 committed blind evaluation"] },
    redlines: { "zh-CN": ["拆封前禁止偷看 Codex/Gemini 结论；难逆决策可切 Fable 5.2 H"], "en-US": ["No peeking before SHA-256 lock; escalate irreversible choices to Fable 5.2 H"] },
    windowsTips: { "zh-CN": "用标准 SHA-256 摘要固定三份评审文件后再统一交 Hub 对账归口。", "en-US": "Hash all three blind evaluations before opening them for Hub reconciliation." },
    snippet: "sha256sum claude_eval.md codex_eval.md gemini_eval.md > blind_lock.sha256",
  },
  {
    id: "T06",
    lane: "tp_claude",
    stage: 3,
    kind: "action",
    x: 790,
    y: 220,
    w: 210,
    h: 96,
    model: "Opus 5.5",
    effort: "H (M/XH)",
    sandbox: "Workstation Track",
    title: { "zh-CN": "Claude 开发线", "en-US": "Claude Dev Track" },
    subtitle: { "zh-CN": "可接高危 · 子代理≤3 (仅 Opus 5.5)", "en-US": "High-Risk Ready · Subagents ≤3" },
    summary: {
      "zh-CN": "承接复杂重构、前端交互与高危核心路径开发；简单任务调 medium，常规用 high，极难任务升 xhigh，并发子代理上限 3。",
      "en-US": "Handles complex refactors, UI interactions, and high-risk logic with effort scaled M/H/XH and at most 3 concurrent subagents.",
    },
    inputs: { "zh-CN": ["定案任务书 + 独占文件清单"], "en-US": ["Approved brief + exclusive file globs"] },
    outputs: { "zh-CN": ["已过单测与构建的分支提交"], "en-US": ["Tested and built branch commits"] },
    redlines: { "zh-CN": ["子代理数 ≤3 且仅限 Opus 5.5；严禁跨目录改写他人文件"], "en-US": ["Max 3 Opus 5.5 subagents; strictly obey exclusive file ownership"] },
    windowsTips: { "zh-CN": "交付前输出真实测试、类型检查与构建命令的退出码 0 证据。", "en-US": "Attach fresh exit-0 typecheck, test, and build outputs on handoff." },
    snippet: "Claude Dev (Opus 5.5 · H, subagents<=3): 独占目录实施 -> TDD 绿灯 -> 交实渲与门禁。",
  },
  {
    id: "T07",
    lane: "tp_claude",
    stage: 4,
    kind: "action",
    x: 1080,
    y: 220,
    w: 210,
    h: 96,
    model: "Opus 5.5",
    effort: "high",
    sandbox: "Isolated Browser QA",
    title: { "zh-CN": "Claude 独立页面实渲审查", "en-US": "Independent Live Render QA" },
    subtitle: { "zh-CN": "独立会话 · 1920×992 · 四项观感", "en-US": "Fresh Session · 1920×992 · 4 Checks" },
    summary: {
      "zh-CN": "仅 UI 改动触发：在独立会话启动真实服务并按桌面/移动端视口实渲截图，核查零报错、零溢出、布局层级与可读性后合流终审。",
      "en-US": "Triggered for UI changes: boots real app in an isolated session, verifies zero console/overflow bugs, and feeds screenshots into Final Gate.",
    },
    inputs: { "zh-CN": ["编译后的生产包与真实本地服务"], "en-US": ["Built production assets and live server"] },
    outputs: { "zh-CN": ["四项观感实渲证据图 (-i)"], "en-US": ["High-res visual verification screenshots (-i)"] },
    redlines: { "zh-CN": ["禁止跳过真实浏览器渲染；所有截图必须以绝对路径送入终审"], "en-US": ["Never skip real browser capture; forward absolute paths to Final Gate"] },
    windowsTips: { "zh-CN": "同步验证 1600×1000 / 1920×992 桌面视口与 390×844 移动视口。", "en-US": "Verify both desktop (1600×1000 / 1920×992) and mobile (390×844) viewports." },
    snippet: "Live Render QA: 0 console errors · 0 page errors · 0 horizontal overflow -> feed -i to Codex Gate",
  },
  {
    id: "T08",
    lane: "tp_claude",
    stage: 5,
    kind: "gate",
    x: 1375,
    y: 190,
    w: 225,
    h: 84,
    model: "Opus 5.5",
    effort: "high",
    sandbox: "Sole Integrator",
    title: { "zh-CN": "Integrator (唯一合入者)", "en-US": "Integrator (Sole Merger)" },
    subtitle: { "zh-CN": "独立会话 · 受控合入 · 推 main", "en-US": "Isolated Session · Controlled Landing" },
    summary: {
      "zh-CN": "全系统唯一的受控合入者：仅在 Codex 唯一代码门禁 PASS 且敏感信息扫描 0 命中后执行合入、打 tag 与远端推送，异常直接 [Hold]。",
      "en-US": "Sole landing authority: merges, tags, and pushes main ONLY after Codex Final Gate PASS and 0-hit secret scan; holds immediately on conflict.",
    },
    inputs: { "zh-CN": ["GATE_VERDICT: PASS + 0 泄漏扫描"], "en-US": ["GATE_VERDICT: PASS + 0-hit secret scan"] },
    outputs: { "zh-CN": ["[Landed] 回执 + 线上 CI/Pages 绿灯"], "en-US": ["[Landed] receipt + green CI/Pages"] },
    redlines: { "zh-CN": ["任何冲突/缺项/P0·P1 一律 [Hold] 退回 Hub，禁止强推"], "en-US": ["[Hold] immediately on any conflict, missing evidence, or open P0/P1"] },
    windowsTips: { "zh-CN": "合入后用 gh run watch --exit-status 确认远端 Actions 全部变绿再回报。", "en-US": "Run gh run watch --exit-status after push to confirm green CI before reporting." },
    snippet: [
      "# Run only your shell's block. Pins clean refs/heads/main HEAD, verifies pinned manifest + screenshots + outgoing history scan, and pushes that exact commit.",
      "# Windows PowerShell 5.1",
      "$ErrorActionPreference = 'Stop'",
      "$symRef = (git symbolic-ref HEAD).Trim()",
      "if ($LASTEXITCODE -ne 0 -or $symRef -cne 'refs/heads/main') { [Console]::Error.WriteLine(\"Expected refs/heads/main (got '$symRef')\"); exit 1 }",
      "$dirty = @(git status --porcelain --untracked-files=all)",
      "if ($LASTEXITCODE -ne 0 -or $dirty.Count -gt 0) { [Console]::Error.WriteLine('Working tree must be clean before gating'); exit 1 }",
      "$sha = (git rev-parse HEAD).Trim()",
      "if ($LASTEXITCODE -ne 0 -or -not $sha) { exit 1 }",
      "& .\\scripts\\dispatch-codex.ps1 -Workspace . -Mode final_gate -Effort xhigh -GitRef $sha -IncludeGlobs 'server/**/*.py,scripts/**,web/src/**/*.ts,web/src/**/*.tsx,web/src/**/*.mjs,.github/workflows/*.yml' -Screenshots @('docs/images/workflow-atlas.png','docs/images/three-party-workflow.png','docs/images/mobile-atlas.png')",
      "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }",
      "python scripts/secret_scan.py .",
      "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }",
      "$symRefAfter = (git symbolic-ref HEAD).Trim()",
      "if ($LASTEXITCODE -ne 0 -or $symRefAfter -cne 'refs/heads/main') { [Console]::Error.WriteLine('Branch changed during gate; aborting push'); exit 1 }",
      "$dirtyAfter = @(git status --porcelain --untracked-files=all)",
      "if ($LASTEXITCODE -ne 0 -or $dirtyAfter.Count -gt 0) { [Console]::Error.WriteLine('Working tree changed during gate; aborting push'); exit 1 }",
      "$headAfter = (git rev-parse HEAD).Trim()",
      "if ($LASTEXITCODE -ne 0 -or $headAfter -ne $sha) { [Console]::Error.WriteLine('HEAD changed during gate; aborting push'); exit 1 }",
      "git push origin \"$($sha):refs/heads/main\"",
      "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }",
      "gh run watch --exit-status",
      "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }",
      "# POSIX Bash",
      "set -euo pipefail",
      "sym_ref=\"$(git symbolic-ref HEAD)\" || exit 1",
      "test \"$sym_ref\" = \"refs/heads/main\" || exit 1",
      "dirty=\"$(git status --porcelain --untracked-files=all)\" || exit 1",
      "test -z \"$dirty\" || exit 1",
      "sha=\"$(git rev-parse HEAD)\" || exit 1",
      "bash scripts/dispatch-codex.sh --workspace . --mode final_gate --effort xhigh --git-ref \"$sha\" --include 'server/**/*.py,scripts/**,web/src/**/*.ts,web/src/**/*.tsx,web/src/**/*.mjs,.github/workflows/*.yml' --screenshot docs/images/workflow-atlas.png --screenshot docs/images/three-party-workflow.png --screenshot docs/images/mobile-atlas.png",
      "python3 scripts/secret_scan.py .",
      "sym_ref_after=\"$(git symbolic-ref HEAD)\" || exit 1",
      "test \"$sym_ref_after\" = \"refs/heads/main\" || exit 1",
      "dirty_after=\"$(git status --porcelain --untracked-files=all)\" || exit 1",
      "test -z \"$dirty_after\" || exit 1",
      "head_after=\"$(git rev-parse HEAD)\" || exit 1",
      "test \"$head_after\" = \"$sha\" || exit 1",
      "git push origin \"${sha}:refs/heads/main\"",
      "gh run watch --exit-status",
    ].join("\n"),
  },
  {
    id: "T09",
    lane: "tp_claude",
    stage: 5,
    kind: "action",
    x: 1375,
    y: 288,
    w: 225,
    h: 84,
    dashed: true,
    model: "Fable 5.2 H",
    effort: "Spot-Check",
    sandbox: "On-Demand (Non-Gate)",
    title: { "zh-CN": "跨模型抽查 (仅负责人点名)", "en-US": "Cross-Model Spot-Check" },
    subtitle: { "zh-CN": "非门禁 · 结论经 Codex 审一次", "en-US": "Non-Blocking · Verified by Codex" },
    summary: {
      "zh-CN": "仅由负责人按批次点名触发的异构模型深度复核，不阻断正常合入；发现的疑点统一回灌给 Codex 审查线二次核验。",
      "en-US": "Optional heterogeneous-model audit triggered only on Owner request; non-blocking, with findings verified once by Codex Gate.",
    },
    inputs: { "zh-CN": ["负责人点名批次范围"], "en-US": ["Owner-designated batch diff"] },
    outputs: { "zh-CN": ["异构视角风险报告"], "en-US": ["Cross-model risk checklist"] },
    redlines: { "zh-CN": ["非门禁通道；发现真实漏洞须经 Codex 复核后再立整改单"], "en-US": ["Non-gating; validate findings via Codex before creating remediation tasks"] },
    windowsTips: { "zh-CN": "适合大版本发布前做一次额外防盲区体检。", "en-US": "Ideal as an extra blind-spot check prior to major releases." },
    snippet: "Spot-Check (Fable 5.2 H, non-gating): batch audit -> cross-verify with Codex Gate",
  },
  {
    id: "T10",
    lane: "tp_codex",
    stage: 1,
    kind: "action",
    x: 210,
    y: 424,
    w: 210,
    h: 96,
    model: "gpt-6.2-sol",
    effort: "xhigh",
    sandbox: "read-only (Fixed)",
    title: { "zh-CN": "Codex 研究线 (正式查证)", "en-US": "Codex Research Track" },
    subtitle: { "zh-CN": "只读 · 竞品检查 / 对账 / 找遗漏", "en-US": "Read-Only · Evidence & Gap Check" },
    summary: {
      "zh-CN": "固定 xhigh 只读查证线程：对现有代码库、协议规范和边界条件做事实核查与对账，向 Hub 回传可复现证据结论。",
      "en-US": "Fixed xhigh read-only research track auditing existing code, specs, and edge cases to deliver verified evidence back to Hub.",
    },
    inputs: { "zh-CN": ["Hub 查证清单与源码包"], "en-US": ["Hub research brief and source snapshot"] },
    outputs: { "zh-CN": ["带行号与反例的事实对账报告"], "en-US": ["Line-cited factual evidence report"] },
    redlines: { "zh-CN": ["严格只读；只查证找遗漏，不越权修改工作区"], "en-US": ["Strictly read-only; never mutate workspace during research"] },
    windowsTips: { "zh-CN": "高不确定性需求先查证再派单，能直接省下多轮返工额度。", "en-US": "Run read-only research first on ambiguous tasks to avoid multi-round rework." },
    snippet: "codex exec --skip-git-repo-check -C . -s read-only --no-subagents -m gpt-6.2-sol --effort xhigh -o research.md -",
  },
  {
    id: "T11",
    lane: "tp_codex",
    stage: 2,
    kind: "action",
    x: 500,
    y: 424,
    w: 210,
    h: 96,
    model: "gpt-6.2-astra",
    effort: "high",
    sandbox: "read-only (≤2 Rounds)",
    title: { "zh-CN": "Codex 讨论线 (两方/三方)", "en-US": "Codex Debate Track" },
    subtitle: { "zh-CN": "codex exec · 两方≤2轮 · 仅议不派", "en-US": "codex exec · ≤2 Rounds · Spec Only" },
    summary: {
      "zh-CN": "参与两方或三方架构讨论与盲评，最多 2 轮即收敛回流 Hub 对账归口；仅议方案不直接派单写代码。",
      "en-US": "Joins 2-party or 3-party blind design discussions capped at 2 rounds before returning consolidated trade-offs to Hub.",
    },
    inputs: { "zh-CN": ["冻结设计方案与查证证据"], "en-US": ["Frozen design spec and evidence"] },
    outputs: { "zh-CN": ["收敛方案建议与风险评分"], "en-US": ["Converged design critique and risk notes"] },
    redlines: { "zh-CN": ["两方讨论严格 ≤2 轮；仅议不派，不越过 Hub 指挥其他线"], "en-US": ["Cap debate at 2 rounds; never dispatch worker tracks directly"] },
    windowsTips: { "zh-CN": "讨论线固定使用 high 档，把 xhigh 额度留给查证与唯一终审门禁。", "en-US": "Keep debate on high effort to conserve xhigh quota for Final Gate." },
    snippet: "codex exec --skip-git-repo-check -C . -s read-only --no-subagents -m gpt-6.2-astra --effort high -o debate.md -",
  },
  {
    id: "T12",
    lane: "tp_codex",
    stage: 3,
    kind: "action",
    x: 790,
    y: 424,
    w: 210,
    h: 96,
    model: "gpt-6.2-sol",
    effort: "H (M/XH)",
    sandbox: "workspace-write (≤3)",
    title: { "zh-CN": "Codex 开发线 (含子代理)", "en-US": "Codex Dev Track" },
    subtitle: { "zh-CN": "可接高危 · 子代理≤3 (显式禁继承)", "en-US": "High-Risk Ready · Subagents ≤3" },
    summary: {
      "zh-CN": "承担高危底层引擎、协议解析、前端模块或测试体系开发；子代理并发上限 3，且必须显式声明模型与档位（禁隐式继承）。",
      "en-US": "Implements high-risk engines, parsers, frontend modules, and tests with <=3 subagents using explicit model/effort overrides.",
    },
    inputs: { "zh-CN": ["Hub 派单任务书 + 独占目录"], "en-US": ["Hub dispatch brief + exclusive globs"] },
    outputs: { "zh-CN": ["全绿测试与编译产物提交"], "en-US": ["Green test suite and compiled artifacts"] },
    redlines: { "zh-CN": ["子代理 ≤3 且显式传 M/H/XH（高危必 XH），禁止隐式继承"], "en-US": ["Max 3 subagents with explicit M/H/XH effort (XH mandatory for high-risk)"] },
    windowsTips: { "zh-CN": "通过本地控制台或 dispatch-codex.ps1 安全喂入 UTF-8 提示词。", "en-US": "Dispatch via Local Console or dispatch-codex.ps1 for safe UTF-8 stdin." },
    snippet: "codex exec --skip-git-repo-check -C . -m gpt-6.2-sol --effort high --approve-for-me -o dev_report.md -",
  },
  {
    id: "T13",
    lane: "tp_codex",
    stage: 4,
    kind: "gate",
    x: 1080,
    y: 424,
    w: 210,
    h: 96,
    model: "gpt-6.2-astra",
    effort: "H / XH",
    sandbox: "read-only (Sole Gate)",
    title: { "zh-CN": "Codex 审查线 (唯一门禁)", "en-US": "Codex Gate (Sole Blocker)" },
    subtitle: { "zh-CN": "护栏先审大纲 · 升XH新开线程", "en-US": "Fresh Thread on XH · Sole Code Gate" },
    summary: {
      "zh-CN": "全系统唯一代码终审门禁：合流全部开发线源码与实渲截图，严查 P0/P1。打回原编写者按线计数，第 3 轮仍未过审触发双方独立推荐交负责人拍板！",
      "en-US": "Sole release-blocking code gate combining all tracks and live screenshots. Counts rejections per track; Round 3 triggers dual independent recommendations to Owner.",
    },
    inputs: { "zh-CN": ["全量源码包 + 独立页面实渲截图 (-i)"], "en-US": ["Full source bundle + live render screenshots (-i)"] },
    outputs: { "zh-CN": ["P0_COUNT / P1_COUNT / VISUAL_GATE / GATE_VERDICT"], "en-US": ["P0_COUNT / P1_COUNT / VISUAL_GATE / GATE_VERDICT"] },
    redlines: {
      "zh-CN": [
        "升 xhigh 必须新开独立只读线程，严禁同线程自审",
        "P0/P1 打回原编写者；按线第 3 轮强制止损→双方独立推荐交负责人拍板",
      ],
      "en-US": [
        "Always start a brand-new read-only thread when escalating to xhigh",
        "Route P0/P1 back to author; at Round 3 escalate dual recommendations to Owner",
      ],
    },
    windowsTips: { "zh-CN": "使用 scripts/verify_gate.py 强校验机器可读尾部与原字节日志，杜绝假 PASS。", "en-US": "Enforce machine-readable footers and raw byte logs with scripts/verify_gate.py." },
    snippet: "# Round 3 fail -> stop-loss & dual independent recommendations to Owner\nVISUAL_GATE: PASS\nP0_COUNT: 0\nP1_COUNT: 0\nGATE_VERDICT: PASS",
  },
  {
    id: "T14",
    lane: "tp_gemini",
    stage: 1,
    kind: "action",
    x: 210,
    y: 632,
    w: 210,
    h: 92,
    model: "gemini-4-neon-high",
    effort: "high",
    sandbox: "Workstation Read-Only",
    title: { "zh-CN": "Gemini 参谋线 (工作站)", "en-US": "Gemini Advisor (Local)" },
    subtitle: { "zh-CN": "只读梳理 · 转交单 · Sidecar 回执", "en-US": "Read-Only · Handoff · Sidecar Ack" },
    summary: {
      "zh-CN": "本机只读参谋：协助负责人梳理需求、起草结构化转交单投递给 Hub，并通过 Sidecar 回执监听把进度和结果转告负责人。",
      "en-US": "Local read-only advisor structuring requirements, writing handoff tickets to Hub, and relaying Sidecar receipts back to Owner.",
    },
    inputs: { "zh-CN": ["负责人初步想法与上下文"], "en-US": ["Initial owner ideas and repo context"] },
    outputs: { "zh-CN": ["标准化转交单 + 异步回执播报"], "en-US": ["Structured handoff ticket + progress relays"] },
    redlines: { "zh-CN": ["工作站本机仅承担参谋线与三方讨论，严禁越权改代码"], "en-US": ["Workstation local Gemini stays read-only (advisory & 3-party debate only)"] },
    windowsTips: { "zh-CN": "全场景统一使用 gemini-4-neon-high，不随意切低档模型导致理解偏差。", "en-US": "Standardize on gemini-4-neon-high across all Gemini tracks for consistency." },
    snippet: "Gemini Advisor (read-only): 梳理边界 -> 写转交单 -> 投递 Claude Hub",
  },
  {
    id: "T15",
    lane: "tp_gemini",
    stage: 2,
    kind: "action",
    x: 500,
    y: 632,
    w: 210,
    h: 92,
    model: "gemini-4-neon-high",
    effort: "high",
    sandbox: "Workstation Blind Dir",
    title: { "zh-CN": "Gemini 三方参评 (工作站)", "en-US": "Gemini 3-Party Evaluator" },
    subtitle: { "zh-CN": "本机 agy -p · 独立目录 · 盲评对账", "en-US": "Local agy -p · Isolated Dir · Blind Eval" },
    summary: {
      "zh-CN": "在独立只读目录执行本机三方盲评，提供多模态与架构视角的第三份独立意见，汇总回 Hub 对账。",
      "en-US": "Runs local blind evaluation in an isolated directory to supply the third independent architecture perspective for Hub reconciliation.",
    },
    inputs: { "zh-CN": ["与 Claude/Codex 完全同份的冻结包"], "en-US": ["Same frozen spec packet as Claude & Codex"] },
    outputs: { "zh-CN": ["第三份独立盲评意见与取舍表"], "en-US": ["Third independent critique and trade-off table"] },
    redlines: { "zh-CN": ["隔离目录盲评，拆封前与其余两方互不可见"], "en-US": ["Isolated blind directory; zero cross-visibility prior to SHA-256 reveal"] },
    windowsTips: { "zh-CN": "固定输出结构化结论与保留项清单，方便 Hub 一键三方对账。", "en-US": "Emit structured risk and trade-off lists for fast 3-way Hub reconciliation." },
    snippet: "agy -p --read-only --dir ./blind_gemini [AGENT DISCUSSION]",
  },
  {
    id: "T16",
    lane: "tp_gemini",
    stage: 3,
    kind: "action",
    x: 790,
    y: 632,
    w: 210,
    h: 92,
    model: "gemini-4-neon-high",
    effort: "high",
    sandbox: "ssh remote-agy (≤3)",
    title: { "zh-CN": "Gemini 开发线 (副机 SSH)", "en-US": "Gemini Dev (SSH Host)" },
    subtitle: { "zh-CN": "禁高危 · 子代理≤3 (inherit)", "en-US": "No High-Risk · Subagents ≤3 (inherit)" },
    summary: {
      "zh-CN": "在隔离副机经 SSH 并行承接中低风险功能、UI 页面与工具脚本开发；并发子代理 ≤3 且统一传 inherit，不碰高危核心路径。",
      "en-US": "Executes standard UI, docs, and tooling tracks on an isolated SSH secondary host with <=3 inherited subagents, excluding high-risk cores.",
    },
    inputs: { "zh-CN": ["Hub 派发的非高危独占模块"], "en-US": ["Hub-dispatched non-high-risk exclusive track"] },
    outputs: { "zh-CN": ["通过本地验证的分支推送"], "en-US": ["Verified branch push ready for Codex Gate"] },
    redlines: { "zh-CN": ["禁止承接高危安全/计费核心；子代理 ≤3 且仅传 inherit"], "en-US": ["Never assign high-risk security/billing cores; cap subagents at 3 (inherit)"] },
    windowsTips: { "zh-CN": "副机执行天然物理隔离，适合大规模并行开发与文案润色。", "en-US": "Secondary-host isolation keeps heavy parallel builds separated from workstation." },
    snippet: "ssh remote-agy 'cd repo && agy -p ...' # subagents<=3, model=inherit",
  },
  {
    id: "T17",
    lane: "tp_gemini",
    stage: 4,
    kind: "action",
    x: 1080,
    y: 632,
    w: 210,
    h: 92,
    dashed: true,
    model: "gemini-4-neon-high",
    effort: "high",
    sandbox: "ssh remote-agy (Async)",
    title: { "zh-CN": "Gemini 文案终审 (SSH)", "en-US": "Gemini Copy QA (SSH)" },
    subtitle: { "zh-CN": "最终定稿权 · 不阻断合入 · 禁换模", "en-US": "Final Copy Authority · Non-Blocking" },
    summary: {
      "zh-CN": "异步把关中英文 README、界面微文案、报错提示与术语一致性；拥有文案定稿权但不阻断代码合入，验收前清标即可。",
      "en-US": "Asynchronously audits bilingual READMEs, UI microcopy, and error messaging with final copy sign-off without blocking code landing.",
    },
    inputs: { "zh-CN": ["全部对外可见文档与 i18n 词条"], "en-US": ["Public READMEs and localized UI strings"] },
    outputs: { "zh-CN": ["文案清标回执与润色补丁"], "en-US": ["Copy clearance receipt and polish diffs"] },
    redlines: { "zh-CN": ["异步不阻断主干合入；禁止中途降级切换模型"], "en-US": ["Keep async and non-blocking; never downgrade model mid-audit"] },
    windowsTips: { "zh-CN": "确保中英文 i18n 键 100% 对等且无生硬机翻。", "en-US": "Verify 100% zh-CN/en-US key parity and natural domain terminology." },
    snippet: "Gemini Copy QA (async, non-blocking): i18n parity + README clarity -> clear before release",
  },
  {
    id: "T18",
    lane: "tp_gemini",
    stage: 5,
    kind: "action",
    x: 1375,
    y: 632,
    w: 225,
    h: 92,
    dashed: true,
    model: "gemini-4-neon-high",
    effort: "high",
    sandbox: "ssh remote-agy (On-Demand)",
    title: { "zh-CN": "Gemini 体验审查 (点名)", "en-US": "Gemini UX Audit" },
    subtitle: { "zh-CN": "批次走查 + 洞察 · 非门禁 · 禁换模", "en-US": "Batch Walkthrough · Non-Gate" },
    summary: {
      "zh-CN": "按批次点名执行端到端交互走查与体验洞察，产出易用性改进清单供下一轮迭代规划，不阻断当前版本发布。",
      "en-US": "On-demand batch UX walkthrough surfacing usability insights for the next milestone without blocking the active release.",
    },
    inputs: { "zh-CN": ["已合入预览环境与用户路径"], "en-US": ["Landed preview environment and user journeys"] },
    outputs: { "zh-CN": ["体验优化与交互洞察报告"], "en-US": ["Actionable UX & usability backlog"] },
    redlines: { "zh-CN": ["非门禁通道；保持统一 Neon High 禁止降档"], "en-US": ["Non-gating track; keep unified Neon High model without downgrading"] },
    windowsTips: { "zh-CN": "将体验洞察直接沉淀为下个版本的需求立项单。", "en-US": "Feed UX findings straight into the next milestone intake." },
    snippet: "Gemini UX Walkthrough (on-demand, non-gating): E2E journey audit -> next-sprint backlog",
  },
];

export const THREE_PARTY_EDGES: WorkflowEdge[] = [
  { id: "TE01", from: "T01", to: "T04", kind: "main", fromSide: "bottom", toSide: "top", label: { "zh-CN": "直达统筹", "en-US": "Hub Intake" }, labelPos: [315, 184] },
  { id: "TE02", from: "T04", to: "T10", kind: "main", fromSide: "bottom", fromOffset: 0.3, toSide: "top", toOffset: 0.3, label: { "zh-CN": "派查证", "en-US": "Research" }, labelPos: [273, 370] },
  { id: "TE03", from: "T10", to: "T04", kind: "feedback", fromSide: "top", fromOffset: 0.7, toSide: "bottom", toOffset: 0.7, label: { "zh-CN": "证据回传", "en-US": "Evidence" }, labelPos: [357, 370] },
  { id: "TE04", from: "T04", to: "T05", kind: "main", fromSide: "right", toSide: "left", label: { "zh-CN": "盲评", "en-US": "Debate" }, labelPos: [460, 268] },
  { id: "TE05", from: "T10", to: "T11", kind: "main", fromSide: "right", toSide: "left" },
  { id: "TE06", from: "T14", to: "T15", kind: "main", fromSide: "right", toSide: "left" },
  { id: "TE07", from: "T05", to: "T02", kind: "reject", fromSide: "top", toSide: "bottom", label: { "zh-CN": "未共识/保留权", "en-US": "Escalate" }, labelPos: [605, 184] },
  {
    id: "TE08",
    from: "T02",
    to: "T06",
    kind: "pass",
    fromSide: "right",
    toSide: "top",
    customControls: [840, 108, 895, 136],
    label: { "zh-CN": "拍板定案", "en-US": "Approved" },
    labelPos: [842, 138],
  },
  { id: "TE09", from: "T05", to: "T06", kind: "main", fromSide: "right", toSide: "left", label: { "zh-CN": "派单", "en-US": "Dispatch" }, labelPos: [750, 268] },
  { id: "TE10", from: "T11", to: "T12", kind: "main", fromSide: "right", toSide: "left" },
  { id: "TE11", from: "T15", to: "T16", kind: "main", fromSide: "right", toSide: "left" },
  { id: "TE12", from: "T06", to: "T07", kind: "main", fromSide: "right", toSide: "left", label: { "zh-CN": "实渲", "en-US": "UI QA" }, labelPos: [1028, 268] },
  { id: "TE13", from: "T12", to: "T13", kind: "main", fromSide: "right", fromOffset: 0.3, toSide: "left", toOffset: 0.3, label: { "zh-CN": "必审", "en-US": "Gate" }, labelPos: [1040, 453] },
  { id: "TE14", from: "T16", to: "T17", kind: "feedback", fromSide: "right", toSide: "left", label: { "zh-CN": "文案", "en-US": "Copy" }, labelPos: [1040, 678] },
  { id: "TE15", from: "T07", to: "T13", kind: "main", fromSide: "bottom", toSide: "top", label: { "zh-CN": "实渲合流终审", "en-US": "Visual+Gate" }, labelPos: [1185, 370] },
  {
    id: "TE16",
    from: "T13",
    to: "T12",
    kind: "reject",
    fromSide: "left",
    fromOffset: 0.75,
    toSide: "right",
    toOffset: 0.75,
    label: { "zh-CN": "P0/P1打回", "en-US": "P0/P1 Fix" },
    labelPos: [1042, 496],
  },
  {
    id: "TE17",
    from: "T13",
    to: "T08",
    kind: "pass",
    fromSide: "right",
    toSide: "left",
    customControls: [1334, 472, 1334, 232],
    label: { "zh-CN": "过审", "en-US": "PASS" },
    labelPos: [1334, 370],
  },
  { id: "TE18", from: "T08", to: "T03", kind: "pass", fromSide: "top", toSide: "bottom", label: { "zh-CN": "[Landed]", "en-US": "[Landed]" }, labelPos: [1488, 169] },
  { id: "TE19", from: "T17", to: "T18", kind: "feedback", fromSide: "right", toSide: "left", label: { "zh-CN": "非阻断", "en-US": "Async" }, labelPos: [1332, 678] },
  { id: "TE20", from: "T03", to: "T09", kind: "feedback", fromSide: "right", toSide: "right", customControls: [1644, 108, 1644, 330] },
  { id: "TE21", from: "T01", to: "T14", kind: "feedback", fromSide: "left", toSide: "left", customControls: [188, 108, 188, 678] },
  {
    id: "TE22", from: "T16", to: "T13", kind: "main",
    fromSide: "top", fromOffset: 0.95, toSide: "bottom", toOffset: 0.8,
    customControls: [1280, 627, 1248, 604],
    label: { "zh-CN": "必审", "en-US": "Code Gate" },
    labelPos: [1248, 564],
  },
  {
    id: "TE23", from: "T13", to: "T16", kind: "reject",
    fromSide: "bottom", fromOffset: 0.1, toSide: "left", toOffset: 0.25,
    customControls: [830, 590, 660, 555],
    label: { "zh-CN": "P0/P1 打回", "en-US": "P0/P1 Fix" },
    labelPos: [890, 561],
  },
  {
    id: "TE24", from: "T13", to: "T06", kind: "reject",
    fromSide: "left", fromOffset: 0.15, toSide: "bottom",
    customControls: [1010, 366, 895, 398],
    label: { "zh-CN": "P0/P1 打回", "en-US": "P0/P1 Fix" },
  },
  {
    id: "TE25", from: "T13", to: "T02", kind: "reject",
    fromSide: "top", fromOffset: 0.1, toSide: "right", toOffset: 0.2,
    customControls: [984, 36, 1135, 84],
    label: { "zh-CN": "3轮止损→拍板", "en-US": "R3 → Owner" },
    labelPos: [924, 82],
  },
];

export const THREE_PARTY_MODEL_MATRIX: ModelRow[] = [
  {
    role: { "zh-CN": "主题统筹 / 页面实渲 / 唯一合入者", "en-US": "Topic Hub / Live Render QA / Sole Integrator" },
    agent: "Claude Code (Workstation)",
    model: "Opus 5.5",
    effort: "high",
    sandbox: "Isolated Desktop Session",
    quotaNote: { "zh-CN": "一主题一会话，独立实渲与唯一合入，严控越界", "en-US": "One session per topic; independent visual QA and sole landing" },
  },
  {
    role: { "zh-CN": "Claude 独立参评 / 跨模型抽查", "en-US": "Blind Evaluator / Cross-Model Spot-Check" },
    agent: "Claude Code (Workstation)",
    model: "Opus 5.5 / Fable 5.2",
    effort: "high",
    sandbox: "No Auto-Memory · SHA-256",
    quotaNote: { "zh-CN": "难逆决策或点名抽查用 Fable 5.2 H，结论回流 Codex 复核", "en-US": "Uses Fable 5.2 H for irreversible or spot-check audits" },
  },
  {
    role: { "zh-CN": "Claude 开发线（可接高危）", "en-US": "Claude Dev Track (High-Risk Ready)" },
    agent: "Claude Code (Workstation)",
    model: "Opus 5.5",
    effort: "H (M / XH)",
    sandbox: "Subagents ≤3 (Opus 5.5)",
    quotaNote: { "zh-CN": "简 M / 常 H / 难 XH，并发子代理不超过 3 个", "en-US": "Scale M/H/XH by risk; max 3 Opus 5.5 subagents" },
  },
  {
    role: { "zh-CN": "Codex 正式查证研究线", "en-US": "Codex Research Track" },
    agent: "Codex CLI (Workstation)",
    model: "gpt-6.2-sol",
    effort: "xhigh",
    sandbox: "read-only (Fixed)",
    quotaNote: { "zh-CN": "固定 xhigh 只读查证、竞品对账与找遗漏", "en-US": "Fixed xhigh read-only fact-checking and gap analysis" },
  },
  {
    role: { "zh-CN": "Codex 两方/三方讨论线", "en-US": "Codex 2/3-Party Debate" },
    agent: "Codex CLI (Workstation)",
    model: "gpt-6.2-astra",
    effort: "high",
    sandbox: "read-only (≤2 Rounds)",
    quotaNote: { "zh-CN": "codex exec 仅议不派，两方最多 2 轮收敛", "en-US": "Spec critique only; <=2 rounds without dispatching workers" },
  },
  {
    role: { "zh-CN": "Codex 开发线（可接高危）", "en-US": "Codex Dev Track (High-Risk Ready)" },
    agent: "Codex CLI (Workstation)",
    model: "gpt-6.2-sol",
    effort: "H (M / XH)",
    sandbox: "workspace-write · Subagents ≤3",
    quotaNote: { "zh-CN": "子代理显式传 M·H·XH（高危必 XH），禁止隐式继承", "en-US": "Explicit M/H/XH on <=3 subagents (XH mandatory for high-risk)" },
  },
  {
    role: { "zh-CN": "Codex 审查线（唯一代码门禁）", "en-US": "Codex Review Gate (Sole Blocker)" },
    agent: "Codex CLI (Fresh Thread)",
    model: "gpt-6.2-astra",
    effort: "H / High-Risk XH",
    sandbox: "read-only (New Thread)",
    quotaNote: { "zh-CN": "升 XH 必新开线程；按线第 3 轮打回触发双推荐交负责人拍板", "en-US": "Fresh thread on XH; Round 3 rejection escalates dual proposals to Owner" },
  },
  {
    role: { "zh-CN": "Gemini 参谋线 & 三方参评", "en-US": "Gemini Local Advisor & 3-Party Eval" },
    agent: "Antigravity (Workstation)",
    model: "gemini-4-neon-high",
    effort: "high",
    sandbox: "Read-Only / Blind Dir",
    quotaNote: { "zh-CN": "工作站本机仅承担只读参谋与独立三方盲评", "en-US": "Workstation Gemini stays read-only for advisory and blind evaluation" },
  },
  {
    role: { "zh-CN": "Gemini 副机开发 / 文案终审 / 体验审查", "en-US": "Gemini SSH Dev / Copy QA / UX Audit" },
    agent: "Antigravity (ssh remote-agy)",
    model: "gemini-4-neon-high",
    effort: "high",
    sandbox: "SSH Host · Subagents ≤3 (inherit)",
    quotaNote: { "zh-CN": "禁接高危；文案与体验审查异步不阻断合入，全场景禁换模", "en-US": "No high-risk cores; async non-blocking copy/UX audits; unified Neon High" },
  },
];

export const ALL_WORKFLOW_NODES: WorkflowNode[] = [...WORKFLOW_NODES, ...THREE_PARTY_NODES];
export const ALL_SWIMLANES: SwimlaneDef[] = [...SWIMLANES, ...THREE_PARTY_SWIMLANES];
