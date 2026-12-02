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

  constructor(
    status: number,
    code: string,
    message: string,
    options: { details?: unknown; traceId?: string } = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = options.details;
    this.traceId = options.traceId;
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

export interface ApiClient {
  request<T>(path: string, options?: RequestOptions): Promise<T>;
  get<T>(path: string, options?: RequestOptions): Promise<T>;
  post<T>(path: string, body?: unknown, options?: RequestOptions): Promise<T>;
  patch<T>(path: string, body?: unknown, options?: RequestOptions): Promise<T>;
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
    });
  }
  return new ApiError(
    response.status,
    `http_${response.status}`,
    response.statusText || "请求失败",
    { traceId: headerTraceId },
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

  return {
    request,
    get: (path, options) => request(path, { ...options, method: "GET" }),
    post: (path, body, options) =>
      request(path, { ...options, method: "POST", body }),
    patch: (path, body, options) =>
      request(path, { ...options, method: "PATCH", body }),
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
