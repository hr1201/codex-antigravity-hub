# Codex × Antigravity Six-Stage Hub Playbook

> Live interactive diagram & script generator: [GitHub Pages](https://hr1201.github.io/codex-antigravity-hub/) · Installable Skill: [`skills/codex-antigravity-hub/SKILL.md`](../skills/codex-antigravity-hub/SKILL.md)

---

## 1. Roles & Reasoning Effort Allocation

| Role | Executor | Model / Effort | Sandbox | Ownership Boundary |
|---|---|---|---|---|
| **Hub Orchestrator & Sole Integrator** | Antigravity | Primary High | Workspace + Playwright | Spec/Contract Lock, ownership split, live rendering, secret scan, controlled git publish |
| **Blind Spec Reviewer** | Codex CLI | `gpt-6.3-astra · high` | `-s read-only --no-subagents` | ≤2 read-only rounds hunting spec/state-machine flaws without editing code |
| **Track A Parallel Dev** | Codex CLI | `gpt-6.3-astra · high` | `--approve-for-me` | Exclusive ownership of frontend/docker/CI/docs with exit-0 verification |
| **Track B Parallel Dev** | Antigravity | Primary High | Disjoint backend globs | Exclusive ownership of backend engine/database with strict TDD |
| **Sole Final Code & Visual Gate** | **Fresh Thread** Codex CLI | **`gpt-6.3-astra · xhigh`** | `-s read-only --no-subagents -i <images>` | Detached from authoring context; hunts P0/P1 counterexamples across code + screenshots |

---

## 2. Six-Stage Closed Loop

1. **Stage 1 — Spec & Blind Review**: Produce a versioned Design Spec + Interface Contract pinning routes, DTOs, error codes, idempotency, and security boundaries. Run ≤2 read-only Codex blind-review rounds (`high`), resolve gaps, and obtain Owner approval.
2. **Stage 2 — Exclusive File Ownership**: Partition directory globs cleanly across Track A and Track B with zero overlap. Any contract change routes back through Hub first.
3. **Stage 3 — Parallel Build**: Execute Track A and Track B concurrently. Both tracks must produce fresh exit-0 typecheck, test, and build evidence.
4. **Stage 4 — Live Single-Port Render Check**: Boot the real server serving compiled static assets, run Playwright across desktop & mobile asserting zero `pageErrors`, zero `consoleErrors`, zero bad responses, and zero horizontal overflow, and save screenshots to `docs/images/`.
5. **Stage 5 — Fresh-Thread `xhigh` Final Gate**:
   - Bundle core files via `scripts/bundle_gate.py` (fail-closed on size overflow) and pipe over `stdin` alongside `-i <screenshots>` into a brand-new read-only `xhigh` thread.
   - Mandate exact footer lines (`P0_COUNT`, `P1_COUNT`, `GATE_VERDICT: PASS|FAIL`). Any missing verdict is classified fail-closed as `INVALID`.
   - Route any P0/P1 finding back to its owning track with a reproducing TDD regression test (`RED -> GREEN`), re-run the full suite, and run a new `xhigh` thread until `0 P0`, `0 P1`, and `GATE_VERDICT: PASS`.
6. **Stage 6 — Zero-Leak Scan & Controlled Publish**: Run `python scripts/secret_scan.py .` (must report `HITS=0`), verify `.gitignore`, commit `main`, tag `v1.0.0`, push, and verify the live repository and GitHub Pages deployment.

---

## 3. Windows & Local Security Field Notes

- **Use `stdin` bundles for Windows `-s read-only` gates**: Windows read-only sandboxes may block nested PowerShell execution inside Codex. Piping `scripts/bundle_gate.py` output over `stdin` gives Codex full visibility with zero sandbox errors.
- **No `shell=True`, strict loopback + CSRF**: `server/hub.py` binds strictly to `127.0.0.1:8788`, requires `X-Hub-Client: codex-antigravity-hub` and same-origin validation on every `POST`, confines workspaces/screenshots against roots and sensitive dirs, and fails closed (`413 BUNDLE_TOO_LARGE`) if a Final Gate bundle exceeds `max_bytes`.
- **Save `xhigh` for the Final Gate**: Running blind review and Track A dev on `high` while concentrating `xhigh` exclusively on fresh-thread Final Gates maximizes defect detection per unit of quota.
