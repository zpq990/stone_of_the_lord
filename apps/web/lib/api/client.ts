import { parseSseStream, type SseEvent } from "./sse";

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:9560";

export interface ApiErrorPayload {
  code: string;
  message: string;
  details?: unknown;
  trace_id?: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details?: unknown;
  readonly traceId?: string;
  readonly retryAfterSeconds?: number;

  constructor(
    status: number,
    code: string,
    message: string,
    options: {
      details?: unknown;
      traceId?: string;
      retryAfterSeconds?: number;
    } = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = options.details;
    this.traceId = options.traceId;
    this.retryAfterSeconds = options.retryAfterSeconds;
  }
}

export interface StreamErrorOptions {
  retryable?: boolean;
  taskId?: string;
  traceId?: string;
}

/** An error delivered inside an already-open SSE stream. */
export class StreamError extends ApiError {
  readonly retryable: boolean;
  readonly taskId?: string;

  constructor(code: string, message: string, options: StreamErrorOptions = {}) {
    super(200, code, message, { traceId: options.traceId });
    this.name = "StreamError";
    this.retryable = options.retryable ?? false;
    this.taskId = options.taskId;
  }
}

export type QueryValue = string | number | boolean | null | undefined;

export interface RequestOptions {
  method?: string;
  body?: unknown;
  query?: Record<string, QueryValue>;
  auth?: boolean;
  idempotencyKey?: string;
  signal?: AbortSignal;
  headers?: HeadersInit;
}

export interface StreamOptions {
  method?: "POST" | "GET";
  body?: unknown;
  query?: Record<string, QueryValue>;
  signal?: AbortSignal;
  headers?: HeadersInit;
}

export interface UploadOptions {
  signal?: AbortSignal;
}

export interface BlobOptions {
  signal?: AbortSignal;
}

export interface ApiClient {
  request<T>(path: string, options?: RequestOptions): Promise<T>;
  get<T>(path: string, options?: RequestOptions): Promise<T>;
  post<T>(path: string, body?: unknown, options?: RequestOptions): Promise<T>;
  patch<T>(path: string, body?: unknown, options?: RequestOptions): Promise<T>;
  upload<T>(path: string, formData: FormData, options?: UploadOptions): Promise<T>;
  blob(path: string, options?: BlobOptions): Promise<Blob>;
  stream(path: string, options?: StreamOptions): AsyncGenerator<SseEvent, void, void>;
}

export interface ApiClientDeps {
  baseUrl?: string;
  getAccessToken: () => string | null;
  refresh: () => Promise<string | null>;
  onUnauthorized?: () => void;
}

function buildUrl(
  baseUrl: string,
  path: string,
  query?: Record<string, QueryValue>,
): string {
  const url = `${baseUrl}${path}`;
  if (!query) return url;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    params.set(key, String(value));
  }
  const qs = params.toString();
  return qs ? `${url}?${qs}` : url;
}

async function toApiError(response: Response): Promise<ApiError> {
  const headerTraceId = response.headers.get("X-Trace-Id") ?? undefined;
  const retryAfterHeader = response.headers.get("Retry-After");
  const retryAfterSeconds =
    retryAfterHeader && /^\d+$/.test(retryAfterHeader)
      ? Number(retryAfterHeader)
      : undefined;
  let payload: ApiErrorPayload | null = null;
  try {
    payload = (await response.json()) as ApiErrorPayload;
  } catch {
    // Non-JSON error body; fall through to a generic error.
  }
  if (payload && typeof payload.code === "string") {
    return new ApiError(response.status, payload.code, payload.message, {
      details: payload.details,
      traceId: payload.trace_id ?? headerTraceId,
      retryAfterSeconds,
    });
  }
  return new ApiError(
    response.status,
    `http_${response.status}`,
    response.statusText || "请求失败",
    { traceId: headerTraceId, retryAfterSeconds },
  );
}

export function createApiClient(deps: ApiClientDeps): ApiClient {
  const baseUrl = (deps.baseUrl ?? API_BASE_URL).replace(/\/$/, "");

  async function request<T>(
    path: string,
    options: RequestOptions = {},
  ): Promise<T> {
    const {
      method = "GET",
      body,
      query,
      auth = true,
      idempotencyKey,
      signal,
      headers: extraHeaders,
    } = options;
    const url = buildUrl(baseUrl, path, query);
    let refreshed = false;
    let refreshedToken: string | null = null;

    while (true) {
      const headers = new Headers(extraHeaders);
      if (body !== undefined) headers.set("Content-Type", "application/json");
      if (auth) {
        const token = refreshedToken ?? deps.getAccessToken();
        if (token) headers.set("Authorization", `Bearer ${token}`);
      }
      if (idempotencyKey) headers.set("Idempotency-Key", idempotencyKey);

      const response = await fetch(url, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        credentials: "include",
        cache: "no-store",
        signal,
      });

      if (response.status === 401 && auth && !refreshed) {
        const error = await toApiError(response);
        if (error.code === "invalid_token") {
          refreshed = true;
          const token = await deps.refresh();
          if (token) {
            refreshedToken = token;
            continue;
          }
          deps.onUnauthorized?.();
        }
        throw error;
      }

      if (!response.ok) throw await toApiError(response);
      if (response.status === 204) return undefined as T;

      const contentType = response.headers.get("content-type") ?? "";
      if (contentType.includes("application/json")) {
        return (await response.json()) as T;
      }
      return (await response.text()) as T;
    }
  }

  async function fetchAuthorized(
    url: string,
    init: RequestInit,
  ): Promise<Response> {
    let refreshed = false;
    let refreshedToken: string | null = null;

    while (true) {
      const headers = new Headers(init.headers);
      const token = refreshedToken ?? deps.getAccessToken();
      if (token) headers.set("Authorization", `Bearer ${token}`);

      const response = await fetch(url, {
        ...init,
        headers,
        credentials: "include",
        cache: "no-store",
      });

      if (response.status === 401 && !refreshed) {
        const error = await toApiError(response);
        if (error.code === "invalid_token") {
          refreshed = true;
          const newToken = await deps.refresh();
          if (newToken) {
            refreshedToken = newToken;
            continue;
          }
          deps.onUnauthorized?.();
        }
        throw error;
      }

      if (!response.ok) throw await toApiError(response);
      return response;
    }
  }

  async function upload<T>(
    path: string,
    formData: FormData,
    options: UploadOptions = {},
  ): Promise<T> {
    const response = await fetchAuthorized(buildUrl(baseUrl, path), {
      method: "POST",
      body: formData,
      signal: options.signal,
    });
    const contentType = response.headers.get("content-type") ?? "";
    if (contentType.includes("application/json")) {
      return (await response.json()) as T;
    }
    return (await response.text()) as T;
  }

  async function blob(
    path: string,
    options: BlobOptions = {},
  ): Promise<Blob> {
    const response = await fetchAuthorized(buildUrl(baseUrl, path), {
      method: "GET",
      signal: options.signal,
    });
    return response.blob();
  }

  async function* stream(
    path: string,
    options: StreamOptions = {},
  ): AsyncGenerator<SseEvent, void, void> {
    const url = buildUrl(baseUrl, path, options.query);
    const method = options.method ?? "POST";
    let refreshed = false;
    let refreshedToken: string | null = null;

    while (true) {
      const headers = new Headers(options.headers);
      if (options.body !== undefined) {
        headers.set("Content-Type", "application/json");
      }
      headers.set("Accept", "text/event-stream");
      const token = refreshedToken ?? deps.getAccessToken();
      if (token) headers.set("Authorization", `Bearer ${token}`);

      const response = await fetch(url, {
        method,
        headers,
        body:
          options.body === undefined ? undefined : JSON.stringify(options.body),
        credentials: "include",
        cache: "no-store",
        signal: options.signal,
      });

      if (response.status === 401 && !refreshed) {
        const error = await toApiError(response);
        if (error.code === "invalid_token") {
          refreshed = true;
          const newToken = await deps.refresh();
          if (newToken) {
            refreshedToken = newToken;
            continue;
          }
          deps.onUnauthorized?.();
        }
        throw error;
      }

      if (!response.ok) throw await toApiError(response);

      const contentType = response.headers.get("content-type") ?? "";
      if (!contentType.includes("text/event-stream")) {
        throw new ApiError(
          response.status,
          "invalid_stream",
          "服务端未返回事件流",
        );
      }
      if (!response.body) {
        throw new ApiError(response.status, "invalid_stream", "响应流为空");
      }

      let taskId: string | undefined;
      let terminal = false;

      for await (const event of parseSseStream(response.body)) {
        if (event.event === "meta") {
          const data = event.data as { task_id?: string } | null;
          if (data && typeof data.task_id === "string") taskId = data.task_id;
        }
        if (event.event === "done") terminal = true;
        if (event.event === "error") {
          const data = (event.data ?? {}) as {
            code?: string;
            message?: string;
            retryable?: boolean;
          };
          throw new StreamError(
            data.code ?? "stream_error",
            data.message ?? "生成失败",
            { retryable: Boolean(data.retryable), taskId },
          );
        }
        yield event;
      }

      if (!terminal) {
        throw new StreamError(
          "stream_incomplete",
          "生成连接中断，请查看历史结果",
          { taskId },
        );
      }
      return;
    }
  }

  return {
    request,
    get: (path, options) => request(path, { ...options, method: "GET" }),
    post: (path, body, options) =>
      request(path, { ...options, method: "POST", body }),
    patch: (path, body, options) =>
      request(path, { ...options, method: "PATCH", body }),
    upload,
    blob,
    stream,
  };
}

export function newIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}
