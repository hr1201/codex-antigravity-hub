import type { LocalizedText } from "./workflowData";

export interface CaseRound {
  round: string;
  verdict: "FAIL" | "PASS";
  p0: number;
  p1: number;
  visual: string;
  testsSummary: LocalizedText;
  summary: LocalizedText;
  keyCatches: Record<"zh-CN" | "en-US", string[]>;
}

export interface BugHighlight {
  id: string;
  severity: "P0" | "P1";
  roundCaught: string;
  category: LocalizedText;
  title: LocalizedText;
  counterexample: LocalizedText;
  permanentFix: LocalizedText;
}

export const CASE_ROUNDS: CaseRound[] = [
  {
    round: "Round 1",
    verdict: "FAIL",
    p0: 4,
    p1: 18,
    visual: "3/4",
    testsSummary: { "zh-CN": "后端 16/16 · 前端 34/34（初版过单测但仍潜伏深坑）", "en-US": "Backend 16/16 · Frontend 34/34 (unit green, hidden defects)" },
    summary: {
      "zh-CN": "首轮 xhigh 独立终审即拦下 4 个高危 P0：跨源凭据随重定向泄漏、隐私遮罩时间精度漂移、307 重定向导致计费双 POST、状态机对账证据不足。",
      "en-US": "Initial fresh-thread xhigh audit caught 4 release-blocking P0s across credential isolation, redaction timing, redirect double-billing, and recovery guards.",
    },
    keyCatches: {
      "zh-CN": [
        "跨 Origin 重定向时 Authorization 头未剥离",
        "POST 提交允许自动重定向导致可能双倍计费",
        "隐私打码窗口用浮点时间判断导致 1 帧边界漏网",
        "未脱敏源视频缩略图误作为列表封面暴露",
      ],
      "en-US": [
        "Authorization header forwarded across cross-origin download redirects",
        "Automatic POST redirects could trigger duplicate upstream billing",
        "Floating-point privacy timestamp window missed single-frame boundaries",
        "Unredacted source thumbnail exposed as project card cover",
      ],
    },
  },
  {
    round: "Round 2",
    verdict: "FAIL",
    p0: 5,
    p1: 13,
    visual: "3/4",
    testsSummary: { "zh-CN": "后端 20/20 · 前端 40/40", "en-US": "Backend 20/20 · Frontend 40/40" },
    summary: {
      "zh-CN": "第二轮终审从「能跑通」深挖到「重启与异常边界」：发现第 25 帧毫秒边界偏差、服务重启后凭据 origin 重绑、Worker 租约栅栏、HTTP 204 无回执误判。",
      "en-US": "Round 2 pushed deep into restart and protocol boundaries: exact frame-25 rounding, post-restart origin rebinding, worker lease fencing, and HTTP 204 receipts.",
    },
    keyCatches: {
      "zh-CN": [
        "24fps 第 25 帧精确时间 1.0416667s 被毫秒四舍五入漏遮",
        "修改环境变量 Base URL 重启后，旧保存密钥被错误绑定到新服务商",
        "Worker 失联恢复时缺少 dispatch_id + worker_owner 双重栅栏",
        "HTTP 204 空响应未进入人工对账状态 (needs_reconciliation)",
      ],
      "en-US": [
        "Exact 24fps frame 25 (1.0416667s) missed under millisecond rounding",
        "Persisted API key silently paired with a changed environment provider base on restart",
        "Stale worker lacked dual (dispatch_id, worker_owner) fencing on recovery",
        "HTTP 204 empty success response bypassed needs_reconciliation guard",
      ],
    },
  },
  {
    round: "Round 3",
    verdict: "FAIL",
    p0: 4,
    p1: 8,
    visual: "4/4 PASS",
    testsSummary: { "zh-CN": "后端 21/21 · 前端 49/49 · 视觉门禁 4/4 全过", "en-US": "Backend 21/21 · Frontend 49/49 · Visual Gate 4/4 PASS" },
    summary: {
      "zh-CN": "视觉实渲 4/4 正式清零；xhigh 终审在多切段非线性剪辑与鉴权中断场景构造出 4 个精妙反例，全部被补进像素级解码测试与前端幂等测试。",
      "en-US": "Visual Gate hit 4/4 PASS; xhigh constructed 4 surgical counterexamples across multi-cut timelines and 401 auth interruptions.",
    },
    keyCatches: {
      "zh-CN": [
        "30fps 录屏经 5 次 0.6s 切片后分别转 24fps 产生 2 帧累计漂移",
        "旧配置无 origin 密钥在用户保存无关设置时被静默重新激活",
        "空 shots 但带有 NEEDS_RECONCILIATION 错误码的任务仍允许重投",
        "提交遇截断 202 后会话过期返回 401，客户端过早丢弃原 request_id",
      ],
      "en-US": [
        "5 fractional 0.6s cuts normalized independently drifted 2 frames ahead of masks",
        "Legacy originless key silently reactivated after saving unrelated provider settings",
        "Empty-shot job with NEEDS_RECONCILIATION error still authorized fresh generation",
        "Truncated 202 followed by HTTP 401 prematurely retired pending request_id",
      ],
    },
  },
  {
    round: "Round 4",
    verdict: "FAIL",
    p0: 3,
    p1: 8,
    visual: "4/4 PASS",
    testsSummary: { "zh-CN": "后端 22/22 · 前端 67/67 · 视觉 4/4 PASS", "en-US": "Backend 22/22 · Frontend 67/67 · Visual 4/4 PASS" },
    summary: {
      "zh-CN": "第四轮深审揪出最后一批「教科书级极深反例」：FPS 转换把被裁源帧移出裁剪窗、1e309 溢出 int()、结构化字典字符串化泄漏与重选文件丢失上传幂等键。",
      "en-US": "Round 4 caught textbook edge cases: FPS conversion shifting a cut source frame past cut bounds, 1e309 OverflowError, dict stringification in DTOs, and file reselection identity loss.",
    },
    keyCatches: {
      "zh-CN": [
        "30fps 第 31 帧 (1.0333s) 经 fps=24 最近邻舍入落到第 25 帧 (1.0417s) 逃出 [0.980, 1.034) 裁剪窗",
        "视觉分析规范化 round(..., 3) 将 [0.900, 1.0004) 截断为 [0.900, 1.000) 放行第 24 帧",
        "JSON 返回 progress: 1e309 解析为 float('inf') 引发 int() OverflowError 丢失任务 ID",
        "前端仅用 WeakMap<File> 缓存上传标识，401 后重选同一录屏生成新 upload_id",
      ],
      "en-US": [
        "30fps frame 31 (1.0333s) mapped to 24fps frame 25 (1.0417s), escaping cut [0.980, 1.034)",
        "Vision normalization round(..., 3) shrank [0.900, 1.0004) to [0.900, 1.000), keeping frame 24",
        "Upstream progress: 1e309 parsed as inf and raised OverflowError inside int(), stranding task ID",
        "WeakMap<File> lost upload_id/request_id when user reselected identical recording after 401",
      ],
    },
  },
  {
    round: "Verified Clean",
    verdict: "PASS",
    p0: 0,
    p1: 0,
    visual: "4/4 PASS",
    testsSummary: { "zh-CN": "后端 23/23 · 前端 70/70 · 0/110 密钥泄漏", "en-US": "Backend 23/23 · Frontend 70/70 · 0/110 Secret Leaks" },
    summary: {
      "zh-CN": "全部 4 轮反例均沉淀为永久 TDD 自动化回归测试（含全视频逐帧像素扫描与重选文件持久化单测），实现 0 已知阻断、0 泄漏可随时发版状态。",
      "en-US": "Every counterexample from Rounds 1–4 locked into permanent TDD regressions (full-frame pixel scans + file-fingerprint upload tests), achieving clean release readiness.",
    },
    keyCatches: {
      "zh-CN": [
        "源帧直采 + 先遮罩后源帧裁剪再 fps=24，彻底消除帧率漂移与帧复活",
        "内容指纹 + sessionStorage 双重守护，跨重选/跨刷新保持同一幂等键",
        "DTO 仅接受原始 string，杜绝任意嵌套对象字符串化",
        "公开文件 110/110 扫描 0 命中，CI 与文档全齐备",
      ],
      "en-US": [
        "Source-frame masking and trimming strictly BEFORE fps=24 eliminates frame drift and resurrection",
        "Content fingerprinting + sessionStorage preserves idempotency across reselection and reload",
        "Strict primitive DTO allowlists prevent structured object stringification",
        "110/110 public files clean (0 secret hits) with full CI coverage",
      ],
    },
  },
];

export const BUG_HIGHLIGHTS: BugHighlight[] = [
  {
    id: "BH-01",
    severity: "P0",
    roundCaught: "R3 → R4",
    category: { "zh-CN": "媒体帧精度与隐私安全", "en-US": "Media Privacy & Frame Precision" },
    title: { "zh-CN": "FPS 转换令被裁敏感帧「复活」逃出裁剪窗", "en-US": "FPS Conversion Resurrected Cut Source Frame" },
    counterexample: {
      "zh-CN": "30fps 视频第 31 帧在 t=1.0333s，隐私裁剪窗为 [0.980, 1.034)。若先转 24fps 再裁剪，FFmpeg 最近邻舍入把该帧映射到 24fps 第 25 帧 (1.0417s)，逃出裁剪窗直接泄漏！",
      "en-US": "Source frame 31 at 30fps (1.0333s) falls inside privacy cut [0.980, 1.034). Converting to 24fps first maps it to output frame 25 (1.0417s), letting the sensitive frame survive!",
    },
    permanentFix: {
      "zh-CN": "改用 -fps_mode passthrough 保留 1:1 源帧，先用 ffprobe 读取精确帧时间戳，在源帧上直接完成遮罩与整数帧 trim 切除，最后才转 24fps；并加全视频解码像素回归测试。",
      "en-US": "Preserve 1:1 source frames via -fps_mode passthrough, probe exact source frame intervals, mask and integer-trim directly on source frames BEFORE fps=24, locked by full-video decoded pixel assertions.",
    },
  },
  {
    id: "BH-02",
    severity: "P0",
    roundCaught: "R2 → R3",
    category: { "zh-CN": "凭据 Origin 强绑定", "en-US": "Credential Origin Isolation" },
    title: { "zh-CN": "遗留无源密钥在保存无关设置后被静默重绑", "en-US": "Legacy Originless Key Silently Rebound to New Host" },
    counterexample: {
      "zh-CN": "旧配置只存了 api_key 没存 origin；切到另一家 Base URL 启动时被正确拦截，但用户随后保存模型参数时把新 Base 写进配置，旧密钥竟然对新服务商生效并外泄！",
      "en-US": "An older secrets file had api_key without an origin. Startup blocked it on a new env base, but saving unrelated settings persisted the new base and silently reactivated the old key.",
    },
    permanentFix: {
      "zh-CN": "读取生效凭据时强制要求存在显式落盘的 *_api_key_origin 且与当前生效 Origin 完全匹配；保存配置未显式替换密钥时自动清除遗留无源密钥。",
      "en-US": "Require an explicit persisted *_api_key_origin matching the effective base origin on every read, and purge originless legacy keys when saving without explicit replacement.",
    },
  },
  {
    id: "BH-03",
    severity: "P0",
    roundCaught: "R3 → R4",
    category: { "zh-CN": "分布式幂等与防重投计费", "en-US": "Idempotency Across Auth & Reload" },
    title: { "zh-CN": "截断 202 + 401 重登 + 重选文件引发重复计费", "en-US": "Truncated 202 + 401 + File Reselection Broke Idempotency" },
    counterexample: {
      "zh-CN": "首提交服务端已受理 (request_id=A) 但响应截断；随后登录过期重试收 401，客户端误以为确定性拒收而销毁 A，重登或重选同一文件生成新 ID B 导致二次扣费。",
      "en-US": "Server accepted request A with a truncated 202 body; retry hit 401 and retired A, or reselecting the same recording created a new File object with a fresh upload_id/request_id B.",
    },
    permanentFix: {
      "zh-CN": "401 永不销毁待决幂等键；严格校验 job_ids 每项为非空字符串；分片上传改用「文件内容指纹 + sessionStorage」持久化，保证重选/刷新均发送完全一致的 [A, A, A]。",
      "en-US": "Never retire pending admissions on 401, strictly validate every job_ids string, and key chunked uploads by file content fingerprint + sessionStorage so retries always send [A, A, A].",
    },
  },
  {
    id: "BH-04",
    severity: "P1",
    roundCaught: "R3 → R4",
    category: { "zh-CN": "边界健壮性与流式契约", "en-US": "Streaming & Boundary Hardening" },
    title: { "zh-CN": "无 Content-Length 流式超限被框架吞成 400 / 1e309 溢出", "en-US": "Streaming 413 Swallowed to 400 & 1e309 Overflow" },
    counterexample: {
      "zh-CN": "FastAPI 解析 multipart 时捕获 receive() 抛出的超限异常并改发 HTTP 400；上游 202 响应含 progress: 1e309 解析为 float('inf') 触发 int() OverflowError 丢弃任务 ID。",
      "en-US": "FastAPI caught middleware receive() limit errors during multipart parsing and sent HTTP 400; upstream progress: 1e309 parsed as inf and crashed int() with OverflowError.",
    },
    permanentFix: {
      "zh-CN": "在 ASGI 中间件同时包裹 send()，超限标志置位后直接拦截 400 并回传标准 413 JSON；所有外部数值解析统一校验 math.isfinite() 与 OverflowError。",
      "en-US": "Wrap ASGI send() to intercept swallowed 400s with authoritative 413 JSON, and guard every numeric parse with math.isfinite() and OverflowError checks.",
    },
  },
];
