import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { setupServer } from "msw/node";
import { http, HttpResponse } from "msw";

import { createApiClient } from "@/lib/api/client";

const BASE = "http://api.test";
const server = setupServer();

beforeAll(() => server.listen());
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

function makeClient(
  overrides: Partial<Parameters<typeof createApiClient>[0]> = {},
) {
  return createApiClient({
    baseUrl: BASE,
    getAccessToken: () => "token-1",
    refresh: vi.fn(async () => null),
    ...overrides,
  });
}

describe("createApiClient", () => {
  it("adds the bearer token and parses JSON", async () => {
    let auth: string | null = null;
    server.use(
      http.get(`${BASE}/items`, ({ request }) => {
        auth = request.headers.get("authorization");
        return HttpResponse.json({ ok: true });
      }),
    );

    const client = makeClient();
    await expect(client.get("/items")).resolves.toEqual({ ok: true });
    expect(auth).toBe("Bearer token-1");
  });

  it("skips empty query values and serializes the rest", async () => {
    let search = "";
    server.use(
      http.get(`${BASE}/list`, ({ request }) => {
        search = new URL(request.url).search;
        return HttpResponse.json({ items: [] });
      }),
    );

    const client = makeClient();
    await client.get("/list", {
      query: { q: "abc", limit: 5, empty: "", missing: undefined },
    });

    const params = new URLSearchParams(search);
    expect(params.get("q")).toBe("abc");
    expect(params.get("limit")).toBe("5");
    expect(params.has("empty")).toBe(false);
    expect(params.has("missing")).toBe(false);
  });

  it("uploads multipart files with auth and parses JSON", async () => {
    let auth: string | null = null;
    let contentType: string | null = null;
    server.use(
      http.post(`${BASE}/files`, ({ request }) => {
        auth = request.headers.get("authorization");
        contentType = request.headers.get("content-type");
        return HttpResponse.json({ id: "material-1" });
      }),
    );

    const formData = new FormData();
    formData.append("file", new Blob(["hello"], { type: "image/png" }), "a.png");
    const client = makeClient();

    await expect(
      client.upload<{ id: string }>("/files", formData),
    ).resolves.toEqual({ id: "material-1" });
    expect(auth).toBe("Bearer token-1");
    expect(contentType).toContain("multipart/form-data");
  });

  it("downloads authenticated blobs", async () => {
    let auth: string | null = null;
    server.use(
      http.get(`${BASE}/files/m1`, ({ request }) => {
        auth = request.headers.get("authorization");
        return new HttpResponse(new Uint8Array([1, 2, 3]), {
          headers: { "Content-Type": "video/mp4" },
        });
      }),
    );

    const client = makeClient();
    const blob = await client.blob("/files/m1");
    expect(auth).toBe("Bearer token-1");
    expect(blob.size).toBe(3);
    expect(blob.type).toBe("video/mp4");
  });

  it("refreshes once on invalid_token and retries with the new token", async () => {
    let calls = 0;
    const seen: Array<string | null> = [];
    server.use(
      http.get(`${BASE}/protected`, ({ request }) => {
        calls += 1;
        seen.push(request.headers.get("authorization"));
        if (calls === 1) {
          return HttpResponse.json(
            { code: "invalid_token", message: "expired", trace_id: "t1" },
            { status: 401 },
          );
        }
        return HttpResponse.json({ ok: true });
      }),
    );

    const refresh = vi.fn(async () => "token-2");
    const client = makeClient({ refresh });
    await expect(client.get("/protected")).resolves.toEqual({ ok: true });

    expect(refresh).toHaveBeenCalledTimes(1);
    expect(seen).toEqual(["Bearer token-1", "Bearer token-2"]);
  });

  it("does not refresh on invalid_credentials", async () => {
    server.use(
      http.post(`${BASE}/login`, () =>
        HttpResponse.json(
          {
            code: "invalid_credentials",
            message: "用户名或密码错误",
            trace_id: "t2",
          },
          { status: 401 },
        ),
      ),
    );

    const refresh = vi.fn(async () => "token-2");
    const client = makeClient({ refresh });

    await expect(
      client.post("/login", { username: "a", password: "b" }, { auth: false }),
    ).rejects.toMatchObject({
      code: "invalid_credentials",
      traceId: "t2",
      status: 401,
    });
    expect(refresh).not.toHaveBeenCalled();
  });

  it("calls onUnauthorized when refresh fails", async () => {
    server.use(
      http.get(`${BASE}/protected`, () =>
        HttpResponse.json(
          { code: "invalid_token", message: "expired", trace_id: "t3" },
          { status: 401 },
        ),
      ),
    );

    const onUnauthorized = vi.fn();
    const client = makeClient({ onUnauthorized });

    await expect(client.get("/protected")).rejects.toMatchObject({
      code: "invalid_token",
    });
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it("normalizes a non-JSON error and keeps the trace header", async () => {
    server.use(
      http.get(`${BASE}/boom`, () =>
        new HttpResponse("bad gateway", {
          status: 502,
          headers: { "X-Trace-Id": "trace-502" },
        }),
      ),
    );

    const client = makeClient();
    await expect(client.get("/boom")).rejects.toMatchObject({
      status: 502,
      code: "http_502",
      traceId: "trace-502",
    });
  });

  it("captures Retry-After on 429", async () => {
    server.use(
      http.post(`${BASE}/rate`, () =>
        HttpResponse.json(
          { code: "rate_limited", message: "too many concurrent generations" },
          { status: 429, headers: { "Retry-After": "30" } },
        ),
      ),
    );

    const client = makeClient();
    await expect(client.post("/rate", {})).rejects.toMatchObject({
      status: 429,
      code: "rate_limited",
      retryAfterSeconds: 30,
    });
  });

  it("returns undefined for 204", async () => {
    server.use(
      http.post(`${BASE}/logout`, () => new HttpResponse(null, { status: 204 })),
    );

    const client = makeClient();
    await expect(client.post("/logout")).resolves.toBeUndefined();
  });

  it("sends the idempotency key when provided", async () => {
    let key: string | null = null;
    server.use(
      http.post(`${BASE}/cards`, ({ request }) => {
        key = request.headers.get("idempotency-key");
        return HttpResponse.json({ id: "card-1" }, { status: 201 });
      }),
    );

    const client = makeClient();
    await client.post("/cards", { name: "测试" }, { idempotencyKey: "uuid-1" });
    expect(key).toBe("uuid-1");
  });
});
