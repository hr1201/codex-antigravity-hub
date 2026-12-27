---
name: codex-antigravity-hub
description: Orchestrate the six-stage Codex x Antigravity Hub multi-agent workflow with locked contracts, exclusive file ownership, live Playwright verification, fresh-thread xhigh Final Gate, and zero-leak publishing.
---

# Codex × Antigravity Hub Collaboration Skill

Use this skill for multi-module features, full-stack refactors, security/billing state machines, or open-source releases where independent architecture review and a fresh-thread Final Code Gate pay off.

## Roles & Effort Tiers

| Role | Executor | Model & Effort | Sandbox |
|---|---|---|---|
| **Hub Orchestrator & Sole Integrator** | Antigravity | Primary High | Workspace + Playwright |
| **Blind Spec Reviewer** | Codex CLI | `gpt-6.3-astra · high` | `-s read-only --no-subagents` |
| **Track A Parallel Dev** | Codex CLI | `gpt-6.3-astra · high` | `--approve-for-me` (`workspace-write`) |
| **Track B Parallel Dev** | Antigravity | Primary High | Disjoint directory globs |
| **Sole Final Code & Visual Gate** | Codex CLI (Fresh Thread) | `gpt-6.3-astra · xhigh` | `-s read-only --no-subagents -i <images>` |

## Six-Stage Execution Protocol

1. **Stage 1 — Spec & Blind Review (`≤2` rounds)**:
   - Draft a versioned Design Spec + Interface Contract (`Contract Lock`) pinning routes, error codes, idempotency keys, and security boundaries.
   - Pipe the spec to a read-only Codex thread (`--effort high`), patch edge cases, and obtain Owner sign-off.
2. **Stage 2 — Zero-Overlap File Ownership**:
   - Assign disjoint globs to Track A (e.g., `web/**`, `docker/**`, `.github/workflows/**`, `README*.md`) and Track B (e.g., `backend/**`, `server/**`). Never allow concurrent edits to the same file.
3. **Stage 3 — Parallel Build + Fresh Self-Tests**:
   - Run Track A (`Codex · high`) and Track B in parallel. Both tracks must verify `typecheck`, unit/integration tests, and production builds exit `0`.
4. **Stage 4 — Live Single-Port Render Check**:
   - Boot the real server serving the built frontend bundle. Verify desktop (`1600×1000`) and mobile (`390×844`) views with Playwright asserting zero `pageErrors`, zero `consoleErrors`, zero bad responses, and zero horizontal overflow. Save screenshots to `docs/images/`.
5. **Stage 5 — Fresh-Thread `xhigh` Final Code & Visual Gate**:
   - Never reuse a dev thread. Bundle core source files via `scripts/bundle_gate.py` (fail-closed on size overflow!) and pipe over stdin to a fresh `-s read-only --no-subagents -m gpt-6.3-astra --effort xhigh -i <screenshots> -o gate_report.md -` run.
   - Require exact footer lines:
     ```text
     P0_COUNT: <int>
     P1_COUNT: <int>
     GATE_VERDICT: PASS|FAIL
     ```
   - Under R6, count P0/P1 rejection rounds per track. Return findings to the owning author. For rounds 1 and 2, reproduce each defect with a failing test, fix it, rerun the full suite and request a fresh `xhigh` gate review.
   - If Round 3 fails, trigger mandatory stop-loss and halt retries. The author and reviewer must each submit an independent recommendation to the Owner for binding arbitration.
   - Proceed only with `P0_COUNT: 0`, `P1_COUNT: 0`, and `GATE_VERDICT: PASS` on three contiguous lines at EOF.
6. **Stage 6 — Zero-Leak Scan & Controlled Publish**:
   - Run `python scripts/secret_scan.py .` and verify `HITS=0`.
   - Confirm `.gitignore` excludes `.venv/`, `node_modules/`, `dist/`, `.hub-runs/`, `.env`, and internal specs before committing and tagging.
