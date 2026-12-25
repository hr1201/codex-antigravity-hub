<p align="center">
  <img src="docs/images/hero-banner.png" alt="Codex x Antigravity Hub Architecture Banner" width="100%" />
</p>

<h1 align="center">Codex × Antigravity Hub</h1>

<p align="center">
  <strong>Six-Stage Multi-Agent Collaboration Atlas · Prompt &amp; Script Studio · Zero-Dependency Local Dispatch Console</strong>
</p>

<p align="center">
  <a href="https://hr1201.github.io/codex-antigravity-hub/"><strong>🌐 Live Interactive Atlas (GitHub Pages)</strong></a>
  ·
  <a href="README.zh-CN.md"><strong>🇨🇳 简体中文文档</strong></a>
  ·
  <a href="docs/PLAYBOOK.en.md"><strong>📘 Deep-Dive Playbook</strong></a>
  ·
  <a href="skills/codex-antigravity-hub/SKILL.md"><strong>🧩 Drop-in Antigravity Skill</strong></a>
</p>

---

## Why Codex × Antigravity Hub?

When a single AI agent writes **and** reviews its own code inside the same conversation thread, blind spots compound — unit tests pass while subtle privacy, credential-isolation, idempotency, or concurrency bugs slip through.

**Codex × Antigravity Hub** codifies a battle-tested **Six-Stage Hub Workflow** that pairs **Antigravity** (Orchestrator, Track B Core Builder, Live Playwright Verifier, Sole Integrator) with local **Codex CLI** (`high` Blind Spec Reviewer, `high` Track A Parallel Builder, and a **brand-new `xhigh` read-only Final Code & Visual Gate**).

### One UI · Two Modes

| Mode | How to Run | What You Get |
|---|---|---|
| **🌐 GitHub Pages Preview Mode** *(Zero Backend)* | Open [`hr1201.github.io/codex-antigravity-hub`](https://hr1201.github.io/codex-antigravity-hub/) | Interactive 14-node swimlane workflow canvas, clickable Node Inspector, Model & Redlines table, Live Prompt / PowerShell / Bash / `SKILL.md` Studio, and an anonymized 4-round `xhigh` Gate Case Replay. |
| **🖥️ Local Dispatch Console Mode** *(Zero `pip install`)* | `python server/hub.py --open` | Unlocks real local `codex exec` dispatching (`blind_review` / `track_dev` / `final_gate`), stdin source bundling (solves Windows `-s read-only` nested-shell limits), real-time SSE log streaming, automated `P0_COUNT`/`P1_COUNT`/`GATE_VERDICT` parsing, and one-click zero-leak secret scanning. |

---

## Visual Tour

### 1. Interactive 6-Stage Swimlane Blueprint & Node Inspector
Click any of the 14 nodes across 4 swimlanes (`Owner`, `Antigravity Hub`, `Codex CLI`, `Quality Gate`) to inspect model effort tiers, sandbox flags, inputs/outputs, hard redlines, Windows field tips, and copyable command snippets.

![Interactive Workflow Atlas](docs/images/workflow-atlas.png)

### 2. Model Tier & Non-Negotiable Redlines Matrix
Conserve quota by running spec blind reviews and Track A development on `high`, reserving maximum `xhigh` reasoning strictly for fresh-thread Final Code & Visual Gates.

![Model Tiers and Redlines Modal](docs/images/node-inspector.png)

### 3. Live Prompt & Script Studio
Configure your project name, local path, Track A/B exclusive globs, model, and screenshot paths to generate safely escaped **Windows PowerShell 5.1**, **macOS/Linux Bash**, **One-Line Antigravity Kickoff**, and downloadable **`SKILL.md`**.

![Prompt and Script Studio](docs/images/prompt-studio.png)

### 4. Dual-Mode Local Dispatch Console & Zero-Leak Scanner
Launch real `codex exec` audits with fail-closed `413 BUNDLE_TOO_LARGE` protection, stream live SSE logs, inspect parsed `GATE_VERDICT` reports, and run zero-leak workspace secret scans before `git push`.

![Local Dispatch Console](docs/images/local-console.png)

---

## Quick Start

### Option 1: Explore Online (Zero Setup)
Visit **[https://hr1201.github.io/codex-antigravity-hub/](https://hr1201.github.io/codex-antigravity-hub/)** directly in your browser.

### Option 2: Run the Local Companion Console (Zero Python Dependencies)
Requires **Python 3.10+** and **Node.js 20+** (for building the frontend once):

```bash
git clone https://github.com/hr1201/codex-antigravity-hub.git
cd codex-antigravity-hub
npm --prefix web install && npm --prefix web run build
python server/hub.py --open
```

The server binds strictly to `http://127.0.0.1:8788` by default, enforces same-origin + `X-Hub-Client` CSRF checks on every `POST`, never executes `shell=True`, and auto-discovers `codex` via `CODEX_BIN`, `PATH`, or WindowsApps.

### Option 3: Install as a Drop-in Antigravity Skill
Copy [`skills/codex-antigravity-hub/SKILL.md`](skills/codex-antigravity-hub/SKILL.md) into your skills folder (e.g., `~/.gemini/config/skills/codex-antigravity-hub/SKILL.md`), then start any new project with:

> *"Follow the `codex-antigravity-hub` six-stage workflow to design, parallel-build, live-render, and xhigh-gate this project."*

---

## Standalone CLI Utilities

Even without starting the web UI, you can invoke the standalone scripts directly:

- **Source bundler for Windows `-s read-only` gates** (fail-closed on overflow):
  ```bash
  python scripts/bundle_gate.py --workspace . --out /tmp/gate_bundle.txt --include "server/**/*.py,web/src/**/*.tsx"
  ```
- **Zero-leak pre-publish secret scanner**:
  ```bash
  python scripts/secret_scan.py .
  ```
- **Cross-platform Codex dispatchers**:
  - Windows PowerShell 5.1: [`scripts/dispatch-codex.ps1`](scripts/dispatch-codex.ps1)
  - macOS / Linux Bash: [`scripts/dispatch-codex.sh`](scripts/dispatch-codex.sh)

---

## Development & Tests

```bash
# Backend companion server tests (Python stdlib + pytest)
pytest server/tests/test_server.py -v

# Frontend typecheck, Vitest suite & GitHub Pages relative build
npm --prefix web run typecheck
npm --prefix web run test
npm --prefix web run build

# Repository zero-leak check
python scripts/secret_scan.py .
```

## License

[MIT License](LICENSE) · Copyright © 2026 Codex × Antigravity Hub Contributors
