export const HUB_CLIENT_HEADER = "codex-antigravity-hub";

export interface LocalHealth {
  connected: boolean;
  version?: string;
  platform?: string;
  python_version?: string;
  codex_found?: boolean;
  codex_path?: string | null;
  codex_version?: string | null;
}

export interface BundlePreviewResult {
  ok: true;
  file_count: number;
  total_bytes: number;
  truncated: boolean;
  files: Array<{ path: string; bytes: number }>;
}

export interface SecretScanResult {
  ok: true;
  scanned_files: number;
  hit_count: number;
  truncated: boolean;
  complete?: boolean;
  unreadable_count?: number;
  unreadable_paths?: string[];
  hits: Array<{ rule: string; file: string; line: number }>;
}

export interface HubRunRecord {
  id: string;
  mode: "blind_review" | "track_dev" | "final_gate";
  workspace: string;
  model: string;
  effort: string;
  allow_write: boolean;
  bundled_files: number;
  bundled_bytes: number;
  screenshots: string[];
  status: "running" | "completed" | "failed" | "cancelled";
  exit_code: number | null;
  verdict: "PASS" | "FAIL" | "INVALID" | null;
  p0_count: number | null;
  p1_count: number | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface HubRunDetail {
  ok: true;
  run: HubRunRecord;
  report_markdown: string;
  log_tail: string[];
}

export class HubApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "HubApiError";
  }
}

export async function probeLocalHealth(): Promise<LocalHealth> {
  // Static GitHub Pages never runs a local Python companion; avoid spurious 404 console noise.
  if (typeof window !== "undefined" && window.location?.hostname?.endsWith(".github.io")) {
    return { connected: false };
  }
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 2500);
  try {
    const res = await fetch("./api/health", {
      method: "GET",
      headers: { Accept: "application/json" },
      signal: controller.signal,
    });
    const contentType = res.headers.get("content-type") || "";
    if (!res.ok || !contentType.toLowerCase().includes("application/json")) {
      return { connected: false };
    }
    const body = (await res.json()) as Record<string, unknown>;
    if (body?.ok !== true || body?.mode !== "local") {
      return { connected: false };
    }
    return {
      connected: true,
      version: String(body.version || "1.0.0"),
      platform: String(body.platform || ""),
      python_version: String(body.python_version || ""),
      codex_found: Boolean(body.codex_found),
      codex_path: (body.codex_path as string | null) ?? null,
      codex_version: (body.codex_version as string | null) ?? null,
    };
  } catch {
    return { connected: false };
  } finally {
    window.clearTimeout(timer);
  }
}

async function postJson<T>(path: string, payload: Record<string, unknown>): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Hub-Client": HUB_CLIENT_HEADER,
    },
    body: JSON.stringify(payload),
  });
  let data: Record<string, unknown> = {};
  try {
    data = (await res.json()) as Record<string, unknown>;
  } catch {
    throw new HubApiError(res.status, "NON_JSON_RESPONSE", `HTTP ${res.status}`);
  }
  if (!res.ok) {
    throw new HubApiError(
      res.status,
      String(data.code || "REQUEST_FAILED"),
      String(data.error || `HTTP ${res.status}`),
    );
  }
  return data as T;
}

export function previewBundle(params: {
  workspace: string;
  include_globs: string[];
  exclude_dirs?: string[];
  max_bytes?: number;
}): Promise<BundlePreviewResult> {
  return postJson<BundlePreviewResult>("./api/bundle-preview", params);
}

export function runSecretScan(params: {
  workspace: string;
  custom_patterns?: string[];
}): Promise<SecretScanResult> {
  return postJson<SecretScanResult>("./api/secret-scan", params);
}

export function launchRun(params: {
  mode: "blind_review" | "track_dev" | "final_gate";
  workspace: string;
  model: string;
  effort: string;
  prompt: string;
  allow_write?: boolean;
  include_globs?: string[];
  screenshot_paths?: string[];
  max_bytes?: number;
}): Promise<{ ok: true; run: HubRunRecord }> {
  return postJson<{ ok: true; run: HubRunRecord }>("./api/runs", params);
}

export async function listRuns(): Promise<HubRunRecord[]> {
  const res = await fetch("./api/runs", { headers: { Accept: "application/json" } });
  if (!res.ok) return [];
  const data = (await res.json()) as { runs?: HubRunRecord[] };
  return Array.isArray(data.runs) ? data.runs : [];
}

export async function getRunDetail(runId: string): Promise<HubRunDetail> {
  const res = await fetch(`./api/runs/${encodeURIComponent(runId)}`, { headers: { Accept: "application/json" } });
  let data: Record<string, unknown> = {};
  try {
    data = (await res.json()) as Record<string, unknown>;
  } catch {
    throw new HubApiError(res.status, "NON_JSON_RESPONSE", `HTTP ${res.status}`);
  }
  if (!res.ok) {
    throw new HubApiError(res.status, String(data.code || "NOT_FOUND"), String(data.error || "Run not found"));
  }
  return data as unknown as HubRunDetail;
}

export function cancelRun(runId: string): Promise<{ ok: true; run: HubRunRecord }> {
  return postJson<{ ok: true; run: HubRunRecord }>(`./api/runs/${encodeURIComponent(runId)}/cancel`, {});
}

export function subscribeRunEvents(
  runId: string,
  handlers: {
    onLog: (line: string) => void;
    onStatus: (run: HubRunRecord) => void;
    onDone: (run: HubRunRecord) => void;
    onError?: () => void;
  },
): () => void {
  const es = new EventSource(`./api/runs/${encodeURIComponent(runId)}/events`);
  let doneSeen = false;
  es.addEventListener("log", (ev) => {
    try {
      const parsed = JSON.parse((ev as MessageEvent).data) as { line?: string };
      if (typeof parsed.line === "string") handlers.onLog(parsed.line);
    } catch {
      // ignore malformed frame
    }
  });
  es.addEventListener("status", (ev) => {
    try {
      const parsed = JSON.parse((ev as MessageEvent).data) as { run?: HubRunRecord };
      if (parsed.run) handlers.onStatus(parsed.run);
    } catch {
      // ignore
    }
  });
  es.addEventListener("done", (ev) => {
    doneSeen = true;
    try {
      const parsed = JSON.parse((ev as MessageEvent).data) as { run?: HubRunRecord };
      if (parsed.run) handlers.onDone(parsed.run);
    } finally {
      es.close();
    }
  });
  es.onerror = () => {
    es.close();
    if (!doneSeen) {
      handlers.onError?.();
    }
  };
  return () => {
    doneSeen = true;
    es.close();
  };
}
