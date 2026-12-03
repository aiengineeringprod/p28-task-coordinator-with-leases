// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, callApi, newIdempotencyKey } from "./api";

afterEach(() => vi.restoreAllMocks());

describe("callApi", () => {
  it("sends the key and returns the parsed body", async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
      new Response(JSON.stringify({ ok: true }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const body = await callApi<{ ok: boolean }>("/api/v1/session", "k-123");
    expect(body.ok).toBe(true);
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect((init.headers as Record<string, string>)["X-API-Key"]).toBe("k-123");
    vi.unstubAllGlobals();
  });

  it("turns the error envelope into a typed ApiError", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(
      JSON.stringify({ error: { code: "FORBIDDEN_ROLE", message: "nope" }, request_id: "r" }), { status: 403 })));
    await expect(callApi("/api/v1/tasks", "k", { method: "POST", body: {} })).rejects.toMatchObject({
      status: 403, code: "FORBIDDEN_ROLE",
    });
    vi.unstubAllGlobals();
  });

  it("falls back to a generic message for non-JSON failures", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("<html>", { status: 502 })));
    const error = await callApi("/api/v1/x", "k").catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).code).toBe("REQUEST_FAILED");
    vi.unstubAllGlobals();
  });

  it("creates prefixed idempotency keys within the header limit", () => {
    const key = newIdempotencyKey("console");
    expect(key.startsWith("console-")).toBe(true);
    expect(key.length).toBeLessThanOrEqual(120);
  });
});
