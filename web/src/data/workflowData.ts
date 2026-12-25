export type Locale = "zh-CN" | "en-US";
export type LocalizedText = Record<Locale, string>;

export type SwimlaneId = "owner" | "hub" | "codex" | "gate";
export type StageFilter = "all" | 1 | 2 | 3 | 4 | 5 | 6;
export type EdgeKind = "main" | "pass" | "reject" | "feedback";
export type NodeKind = "action" | "decision" | "gate" | "terminal";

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

export const CANVAS_WIDTH = 1520;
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
    x: 205,
    y: 44,
    w: 175,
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
    x: 445,
    y: 44,
    w: 185,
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
    x: 205,
    y: 208,
    w: 185,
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
    x: 225,
    y: 398,
    w: 190,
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
    x: 445,
    y: 208,
    w: 185,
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
    x: 675,
    y: 208,
    w: 185,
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
    x: 675,
    y: 398,
    w: 185,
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
    x: 900,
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
    x: 900,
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
    snippet: "python scripts/bundle_gate.py --out gate.txt\ncodex exec --skip-git-repo-check -C . -s read-only --no-subagents -m gpt-6.3-astra --effort xhigh -i docs/images/workflow-atlas.png -o gate_report.md - < gate.txt",
  },
  {
    id: "N10",
    lane: "gate",
    stage: 5,
    kind: "decision",
    x: 910,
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
    x: 645,
    y: 576,
    w: 185,
    h: 76,
    model: "Track A / B",
    effort: "TDD Fix",
    sandbox: "By Ownership",
    title: { "zh-CN": "按归属打回修复与补测", "en-US": "Loopback Fix & TDD" },
    subtitle: { "zh-CN": "先写复现反例 → 修复 → 复审", "en-US": "Repro Test → Fix → Re-Gate" },
    summary: {
      "zh-CN": "按目录归属把 P0/P1 精准打回原开发线（Track A 仍由 Codex 修，Track B 由 Hub 修），每条问题必须补齐覆盖反例的自动化回归测试。",
      "en-US": "Routes every P0/P1 finding back to its owning track, requiring a reproducing regression test before re-entering a fresh xhigh gate.",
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
    x: 1120,
    y: 208,
    w: 170,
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
    x: 1320,
    y: 208,
    w: 170,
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
    x: 1315,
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
  { id: "E08", from: "N07", to: "N08", kind: "main", fromSide: "right", toSide: "bottom" },
  { id: "E09", from: "N08", to: "N09", kind: "main", fromSide: "bottom", toSide: "top", label: { "zh-CN": "全量源码 + 实渲图", "en-US": "Bundle + -i" } },
  { id: "E10", from: "N09", to: "N10", kind: "main", fromSide: "bottom", toSide: "top", label: { "zh-CN": "裁决", "en-US": "Verdict" } },
  { id: "E11", from: "N10", to: "N11", kind: "reject", fromSide: "left", toSide: "right", label: { "zh-CN": "P0/P1 打回", "en-US": "P0/P1 Fail" } },
  { id: "E12", from: "N11", to: "N07", kind: "reject", fromSide: "top", toSide: "bottom", label: { "zh-CN": "回归修复", "en-US": "TDD Fix" } },
  { id: "E13", from: "N11", to: "N09", kind: "feedback", fromSide: "top", toSide: "left", bendY: 512, label: { "zh-CN": "新线程复审", "en-US": "Fresh Re-Gate" } },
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
];
