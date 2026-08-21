import { authStore, refreshAccessToken } from "./auth";

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

function authHeaders(headers?: HeadersInit): Headers {
  const result = new Headers(headers);
  const token = authStore.accessToken();
  if (token) result.set("Authorization", `Bearer ${token}`);
  return result;
}

export async function api<T>(url: string, options: RequestInit = {}, retry = true): Promise<T> {
  const response = await fetch(url, { ...options, headers: authHeaders(options.headers) });
  if (response.status === 401 && retry) {
    if (await refreshAccessToken()) return api<T>(url, options, false);
    if (!window.location.pathname.endsWith("/login")) window.location.assign("/workbench/login");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail : data.error?.message || `请求失败（${response.status}）`;
    throw new ApiError(detail, response.status);
  }
  return data as T;
}

export async function streamNdjson<T extends { event?: string }>(
  url: string,
  body: unknown,
  onEvent: (event: T) => void,
  options: { signal?: AbortSignal; timeoutMs?: number } = {},
  retry = true,
): Promise<void> {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort("timeout"), options.timeoutMs ?? 60_000);
  const relayAbort = () => controller.abort(options.signal?.reason || "cancelled");
  options.signal?.addEventListener("abort", relayAbort, { once: true });
  try {
    const headers = authHeaders({ "Content-Type": "application/json" });
    const response = await fetch(url, { method: "POST", headers, body: JSON.stringify(body), signal: controller.signal });
    if (response.status === 401 && retry) {
      if (await refreshAccessToken()) {
        window.clearTimeout(timeout);
        options.signal?.removeEventListener("abort", relayAbort);
        return streamNdjson(url, body, onEvent, options, false);
      }
      if (!window.location.pathname.endsWith("/login")) window.location.assign("/workbench/login");
    }
    const requestId = response.headers.get("X-Request-ID");
    if (!response.ok || !response.body) {
      const data = await response.json().catch(() => ({}));
      throw new ApiError(`${data.detail || `请求失败（${response.status}）`}${requestId ? ` · ${requestId}` : ""}`, response.status);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let terminal = false;
    const consume = (line: string) => {
      if (!line.trim()) return;
      let event: T;
      try { event = JSON.parse(line) as T; }
      catch { throw new ApiError(`流式响应格式错误${requestId ? ` · ${requestId}` : ""}`, 502); }
      onEvent(event);
      if (event.event === "done") terminal = true;
      if (event.event === "error") {
        terminal = true;
        const detail = String((event as Record<string, unknown>).message || "Agent 执行失败");
        throw new ApiError(`${detail}${requestId ? ` · ${requestId}` : ""}`, 502);
      }
    };
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";
      lines.forEach(consume);
      if (done) break;
    }
    consume(buffer);
    if (!terminal) throw new ApiError(`连接提前结束，请重试${requestId ? ` · ${requestId}` : ""}`, 502);
  } catch (error) {
    if (controller.signal.aborted) {
      const timedOut = controller.signal.reason === "timeout";
      throw new ApiError(timedOut ? "Agent 响应超时，请重试" : "本次请求已取消", timedOut ? 408 : 499);
    }
    throw error;
  } finally {
    window.clearTimeout(timeout);
    options.signal?.removeEventListener("abort", relayAbort);
  }
}

export function jsonOptions(method: string, body?: unknown): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) };
}

export function formatTime(value?: string): string {
  return value ? new Intl.DateTimeFormat("zh-CN", { dateStyle: "short", timeStyle: "short", hour12: false }).format(new Date(value)) : "—";
}
