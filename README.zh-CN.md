<p align="center">
  <img src="docs/images/hero-banner.png" alt="Codex x Antigravity Hub 架构主视觉" width="100%" />
</p>

<h1 align="center">Codex × Antigravity Hub</h1>

<p align="center">
  <strong>六阶段多 Agent 协作交互蓝图 · 提示词与脚本工坊 · 零依赖本地 Codex 派发控制台</strong>
</p>

<p align="center">
  <a href="https://hr1201.github.io/codex-antigravity-hub/"><strong>🌐 在线交互网页（GitHub Pages）</strong></a>
  ·
  <a href="README.md"><strong>🇺🇸 English README</strong></a>
  ·
  <a href="docs/PLAYBOOK.md"><strong>📘 中文深度实战手册</strong></a>
  ·
  <a href="skills/codex-antigravity-hub/SKILL.md"><strong>🧩 可安装 Antigravity Skill</strong></a>
</p>

---

## 为什么需要 Codex × Antigravity Hub？

单一 AI 模型在同一个会话里「既写代码又审自己」，极易产生上下文惯性盲区——明明单元测试全绿，线上却依然潜伏跨源凭据泄漏、帧率裁剪漂移、401 鉴权中断破坏幂等性或流式超限异常被框架吞掉等深坑。

**Codex × Antigravity Hub** 将经全栈项目多轮打磨验证的**六阶段 Hub 协作体系**封装为一个**双模合一**的开源工具：

- **Antigravity（Hub 统筹大脑 / Track B 后端核心 / 真实页面实渲 / 唯一合入者）**
- **本地 Codex CLI（只读架构盲评 `high` / Track A 并行开发 `high` / 全新线程 `xhigh` 唯一代码终审门禁）**

### 一套界面 · 双模自适应

| 运行模式 | 启动方式 | 核心能力 |
|---|---|---|
| **🌐 GitHub Pages 在线预览模式** *(零后端)* | 直接打开 [`hr1201.github.io/codex-antigravity-hub`](https://hr1201.github.io/codex-antigravity-hub/) | 14 节点 4 泳道交互蓝图、点击节点查细则与 Windows 避坑点、模型与红线总表、实时提示词/PowerShell/Bash/`SKILL.md` 生成工坊、4 轮 `xhigh` 终审脱敏实战回放。 |
| **🖥️ 本地真实控制台模式** *(零 `pip install`)* | `python server/hub.py --open` | 自动探测本机 `/api/health` 解锁真实派发：一键拉起本地 `codex exec`（盲评 / Track A 开发 / `xhigh` 终审）、stdin 源码打包绕过 Windows 只读沙箱限制、SSE 实时日志流、自动解析 `P0_COUNT`/`P1_COUNT`/`GATE_VERDICT` 与一键敏感信息零泄漏扫描。 |

---

## 界面实渲一览

### 1. 六阶段交互泳道图与节点细则抽屉
支持按阶段 Tab 高亮聚焦、画布滚轮缩放与拖拽，点击任意节点立即展开模型档位、沙箱策略、输入输出、红线约束与一键复制指令。

![交互流程地图与节点抽屉](docs/images/workflow-atlas.png)

### 2. 模型推理档位与五条硬红线总表
把昂贵但威力极强的 `xhigh` 集中用在全新线程唯一代码终审门禁，日常开发与盲评统一使用 `high` 兼顾速度与额度。

![模型档位与红线总表](docs/images/node-inspector.png)

### 3. 提示词与脚本实时工坊
填入项目名、本地目录、Track A/B 独占路径和实渲截图，实时生成带安全转义的 **Antigravity 一句话启动词**、**Windows PowerShell 5.1 脚本**、**macOS/Linux Bash 脚本** 与 **可下载 `SKILL.md`**。

![提示词与脚本工坊](docs/images/prompt-studio.png)

### 4. 本地真实派发控制台与零泄漏扫描
纯 Python 3.10+ 标准库驱动，默认仅监听 `127.0.0.1:8788` 并强制同源 `Origin` + `X-Hub-Client` CSRF 防护；`final_gate` 源码包超限返回 `413` 拒发（绝不静默截断造成假 `PASS`）。

![本地控制台与零泄漏扫描](docs/images/local-console.png)

---

## 快速上手

### 方式一：浏览器直接体验（零安装）
直接访问在线交互站点：**[https://hr1201.github.io/codex-antigravity-hub/](https://hr1201.github.io/codex-antigravity-hub/)**

### 方式二：本地一键启动真实控制台（零 Python 第三方依赖）
需要本机已安装 **Python 3.10+** 与 **Node.js 20+**（首次构建前端）：

```powershell
git clone https://github.com/hr1201/codex-antigravity-hub.git
cd codex-antigravity-hub
npm --prefix web install
npm --prefix web run build
python server/hub.py --open
```

> 启动后浏览器会自动打开 `http://127.0.0.1:8788`，顶部状态灯变为绿色 **「本地控制台已连接」**，自动识别本机 `codex` CLI（兼容 `CODEX_BIN`、`PATH` 与 WindowsApps 安装路径）。

### 方式三：安装为 Antigravity 技能直接复用
将 [`skills/codex-antigravity-hub/SKILL.md`](skills/codex-antigravity-hub/SKILL.md) 复制到你的本地技能目录（例如 `~/.gemini/config/skills/codex-antigravity-hub/SKILL.md`），以后开任何新项目只需说一句：

> 「按 `codex-antigravity-hub` 六阶段 Hub 协作方案推进本次项目。」

---

## 独立命令行工具（不启网页也能用）

- **Windows 只读终审源码打包器**（超限自动退出码 2 阻断）：
  ```powershell
  python scripts/bundle_gate.py --workspace . --out "$env:TEMP\gate_bundle.txt" --include "server/**/*.py,web/src/**/*.tsx"
  ```
- **发版前敏感信息零泄漏扫描器**：
  ```powershell
  python scripts/secret_scan.py .
  ```
- **开箱即用派发脚本**：
  - Windows PowerShell 5.1：[`scripts/dispatch-codex.ps1`](scripts/dispatch-codex.ps1)
  - macOS / Linux Bash：[`scripts/dispatch-codex.sh`](scripts/dispatch-codex.sh)

---

## 本地测试与校验

```powershell
pytest server/tests/test_server.py -v
npm --prefix web run typecheck
npm --prefix web run test
npm --prefix web run build
python scripts/secret_scan.py .
```

## 开源协议

[MIT License](LICENSE) · Copyright © 2026 Codex × Antigravity Hub Contributors
