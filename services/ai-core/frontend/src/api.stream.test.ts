import { afterEach, describe, expect, it, vi } from "vitest";
import { streamNdjson } from "./api";

const encoder = new TextEncoder();
function response(chunks: string[], status = 200) {
  return new Response(new ReadableStream({ start(controller) { chunks.forEach(chunk => controller.enqueue(encoder.encode(chunk))); controller.close(); } }), { status, headers: { "X-Request-ID": "req-test" } });
}

describe("streamNdjson", () => {
  afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); sessionStorage.clear(); });

  it("解析拆包、粘包和末尾无换行", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(response([
      '{"event":"session","session_id":"s1"}\n{"event":"del',
      'ta","content":"你"}\n{"event":"delta","content":"好"}\n{"event":"done","answer":"你好"}',
    ]));
    const events: Array<{ event: string }> = [];
    await streamNdjson<{ event: string }>("/stream", {}, event => events.push(event));
    expect(events.map(item => item.event)).toEqual(["session", "delta", "delta", "done"]);
  });

  it("连接缺少 done 时给出明确错误", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(response(['{"event":"delta","content":"半条"}\n']));
    await expect(streamNdjson("/stream", {}, () => undefined)).rejects.toMatchObject({ status: 502 });
  });

  it("将 error 事件转换为包含 Request ID 的异常", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(response(['{"event":"error","message":"上游不可用"}\n']));
    await expect(streamNdjson("/stream", {}, () => undefined)).rejects.toMatchObject({ name: "Error", message: expect.stringContaining("req-test"), status: 502 });
  });

  it("支持主动取消", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((_url, init) => new Promise((_resolve, reject) => init?.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")))));
    const controller = new AbortController();
    const pending = streamNdjson("/stream", {}, () => undefined, { signal: controller.signal });
    controller.abort("cancelled");
    await expect(pending).rejects.toMatchObject({ status: 499 });
  });

  it("401 后刷新 token 并只重试一次", async () => {
    sessionStorage.setItem("xiaolan_refresh_token", "refresh-token");
    const fetchMock = vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response("{}", { status: 401 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ access_token: "new-access", refresh_token: "new-refresh", role: "operator" }), { status: 200, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(response(['{"event":"done","answer":"ok"}\n']));
    await streamNdjson("/stream", {}, () => undefined);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(new Headers(fetchMock.mock.calls[2][1]?.headers).get("Authorization")).toBe("Bearer new-access");
  });

  it("超时会中止请求并返回 408", async () => {
    vi.useFakeTimers();
    vi.spyOn(globalThis, "fetch").mockImplementation((_url, init) => new Promise((_resolve, reject) => init?.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")))));
    const pending = streamNdjson("/stream", {}, () => undefined, { timeoutMs: 10 });
    const assertion = expect(pending).rejects.toMatchObject({ status: 408 });
    await vi.advanceTimersByTimeAsync(11);
    await assertion;
    vi.useRealTimers();
  });
});
