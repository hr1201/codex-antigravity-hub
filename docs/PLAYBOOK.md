# Codex × Antigravity 六阶段 Hub 协作深度实战手册

> 配套交互蓝图与脚本工坊：[在线打开 GitHub Pages](https://hr1201.github.io/codex-antigravity-hub/) · 对应可安装 Skill：[`skills/codex-antigravity-hub/SKILL.md`](../skills/codex-antigravity-hub/SKILL.md)

---

## 1. 角色分工与模型推理档位策略

| 角色 | 承担方 | 推荐模型 / 档位 | 沙箱与权限 | 核心边界 |
|---|---|---|---|---|
| **Hub 统筹大脑 & 唯一合入者** | Antigravity | 主力高推理模型 | 工作区 + Playwright | 需求拆解、契约锁死、目录派工、真机实渲、零泄漏扫描与 Git 发布 |
| **独立架构盲评线** | Codex CLI | `gpt-6.3-astra · high` | `-s read-only --no-subagents` | ≤2 轮只读评审，只挑漏洞不改代码 |
| **Track A 并行开发线** | Codex CLI | `gpt-6.3-astra · high` | `--approve-for-me` | 独占前端/容器/CI/文档，交付须附 `typecheck/test/build` 全 0 退出码 |
| **Track B 并行开发线** | Antigravity | 主力高推理模型 | 独占后端/引擎目录 | 严禁越界修改 Track A 文件；全量 TDD 覆盖 |
| **唯一代码终审门禁 (Final Gate)** | **全新线程** Codex CLI | **`gpt-6.3-astra · xhigh`** | `-s read-only --no-subagents -i <截图>` | 脱离编写上下文，集中最强算力抓 P0/P1 反例 |

---

## 2. 六阶段闭环流程

1. **阶段 ① 需求与盲评定案**：Hub 产出带版本号的 Design Spec + Interface Contract（锁定路由、DTO、错误码、幂等与安全红线），交只读 Codex (`high`) 盲评 ≤2 轮，补齐漏洞后由负责人拍板。
2. **阶段 ② 契约锁死与权属隔离**：显式划定互不重叠的 Track A 与 Track B 目录 glob；任何契约修改须回 Hub 同步，杜绝覆盖冲突。
3. **阶段 ③ 双线并行开发**：Track A 与 Track B 同步实施，各自完成本地全量单测与构建验证。
4. **阶段 ④ 真实服务联调与页面实渲**：启动真实单端口服务托管编译后的静态前端，用 Playwright 跑桌面端与移动端，强制校验零控制台报错、零页面异常、零网络错包与零横向溢出，保存实渲图用于 `-i` 视觉门禁。
5. **阶段 ⑤ 全新线程 `xhigh` 终审闭环**：
   - 使用 `scripts/bundle_gate.py` 将核心源码打包经 `stdin` 投喂，附带实渲截图 `-i` 与机器可读尾行约定（`P0_COUNT` / `P1_COUNT` / `GATE_VERDICT: PASS|FAIL`）。
   - 出现任何 P0/P1：按目录归属打回原开发线，先写复现反例的自动化测试（RED → GREEN），再开新一轮独立 `xhigh` 线程复审，直到 **`0 P0 / 0 P1` 且 `GATE_VERDICT: PASS`**。
6. **阶段 ⑥ 零泄漏扫描与受控发布**：运行 `python scripts/secret_scan.py .` 确认 `HITS=0`，检查 `.gitignore` 排除运行产物与内部计划文档后，由唯一 Integrator 提交 `main`、打 Tag 并推送 GitHub。

---

## 3. Windows PowerShell 5.1 实战避坑清单

1. **避免超长参数与引号灾难**：始终将 Prompt / 源码包写入 UTF-8 无 BOM 临时文件，经 `stdin` 管道传入 `codex exec ... -`；在 PowerShell 中用单引号字面量 `'...'`（仅将内部 `'` 转义为 `''`）彻底防止 `$` 和反引号被误展开。
2. **绕过 Windows `-s read-only` 子 Shell 限制**：Windows 下的只读沙箱可能会拦截 Codex 内部启动子 PowerShell，导致其无法自行读取代码。用 `scripts/bundle_gate.py` 预先把全部核心源码拼装成带 `===== FILE: rel/path =====` 标记的单文件经 `stdin` 传入，即可零报错做全仓深度审计。
3. **Fail-Closed 打包防假 PASS**：`bundle_gate.py` 与 `server/hub.py` 在 `final_gate` 模式下遇到源码包超限时直接返回错误（退出码 `2` / HTTP `413`），宁可收窄 glob 也绝不静默截断遗漏关键文件。
4. **PowerShell 5.1 命令串接**：PowerShell 5.1 不支持 `&&`，串联命令应分号分隔并检查 `$LASTEXITCODE`。
5. **额度最优分配**：开发和盲评统一用 `high`，仅把 `xhigh` 留给全新线程 Final Gate，能以最低额度开销换取最高缺陷检出率。
