import type { SseEvent } from "@/lib/api/sse";

export type AggregateOverallStatus =
  | "idle"
  | "streaming"
  | "done"
  | "error"
  | "cancelled";

export type AggregateStreamStatus = "running" | "done" | "error" | "detached";

export interface AggregateStreamError {
  code: string;
  message: string;
  retryable?: boolean;
}

export interface AggregateStreamState {
  streamId: string;
  agent: string;
  taskId?: string;
  model?: string;
  text: string;
  status: AggregateStreamStatus;
  resultId?: string;
  error?: AggregateStreamError;
  searchDegraded?: boolean;
  retrievalDegraded?: boolean;
  searchCacheHit?: boolean;
  deepFallback?: string | null;
}

export interface AggregateState {
  status: AggregateOverallStatus;
  aggregateId?: string;
  streams: Record<string, AggregateStreamState>;
  order: string[];
  error?: AggregateStreamError;
}

export const INITIAL_AGGREGATE_STATE: AggregateState = {
  status: "idle",
  streams: {},
  order: [],
};

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object"
    ? (value as Record<string, unknown>)
    : null;
}

function asString(value: unknown): string | undefined {
  return typeof value === "string" && value ? value : undefined;
}

function asError(value: unknown): AggregateStreamError | undefined {
  const record = asRecord(value);
  if (!record || typeof record.code !== "string") return undefined;
  return {
    code: record.code,
    message:
      typeof record.message === "string" ? record.message : "生成失败",
    retryable: Boolean(record.retryable),
  };
}

function ensureStream(
  state: AggregateState,
  streamId: string,
  agent?: string,
): AggregateStreamState {
  return (
    state.streams[streamId] ?? {
      streamId,
      agent: agent ?? streamId,
      text: "",
      status: "running",
    }
  );
}

function withStream(
  state: AggregateState,
  streamId: string,
  stream: AggregateStreamState,
): AggregateState {
  return {
    ...state,
    streams: { ...state.streams, [streamId]: stream },
    order: state.order.includes(streamId)
      ? state.order
      : [...state.order, streamId],
  };
}

/** Replace stream text with a batched snapshot from the hook's buffer. */
export function applyStreamTexts(
  state: AggregateState,
  texts: Record<string, string>,
): AggregateState {
  const entries = Object.entries(texts);
  if (entries.length === 0) return state;
  let next = state;
  for (const [streamId, text] of entries) {
    const stream = ensureStream(next, streamId);
    if (stream.text === text) continue;
    next = withStream(next, streamId, { ...stream, text });
  }
  return next;
}

export function reduceAggregateEvent(
  state: AggregateState,
  event: SseEvent,
): AggregateState {
  const payload = asRecord(event.data) ?? {};

  if (event.event === "meta") {
    const items = Array.isArray(payload.streams) ? payload.streams : [];
    const streams: Record<string, AggregateStreamState> = { ...state.streams };
    const order = [...state.order];
    for (const item of items) {
      const record = asRecord(item);
      const streamId = asString(record?.stream_id);
      if (!record || !streamId) continue;
      const existing = state.streams[streamId];
      const status: AggregateStreamStatus =
        existing && existing.status !== "running"
          ? existing.status
          : record.status === "failed"
            ? "error"
            : "running";
      streams[streamId] = {
        ...existing,
        streamId,
        agent: asString(record.agent) ?? existing?.agent ?? streamId,
        taskId: asString(record.task_id) ?? existing?.taskId,
        model: asString(record.model) ?? existing?.model,
        text: existing?.text ?? "",
        status,
        error:
          status === "error"
            ? (existing?.error ?? asError(record.error))
            : existing?.error,
      };
      if (!order.includes(streamId)) order.push(streamId);
    }
    return {
      ...state,
      aggregateId: asString(payload.aggregate_id) ?? state.aggregateId,
      status: state.status === "idle" ? "streaming" : state.status,
      streams,
      order,
    };
  }

  if (event.event === "token") {
    const streamId = asString(payload.stream_id);
    const delta = asString(payload.delta);
    if (!streamId || !delta) return state;
    const stream = ensureStream(state, streamId, asString(payload.agent));
    return withStream(state, streamId, {
      ...stream,
      text: stream.text + delta,
    });
  }

  if (event.event === "stream_done") {
    const streamId = asString(payload.stream_id);
    if (!streamId) return state;
    const stream = ensureStream(state, streamId, asString(payload.agent));
    return withStream(state, streamId, {
      ...stream,
      status: "done",
      taskId: asString(payload.task_id) ?? stream.taskId,
      resultId: asString(payload.result_id) ?? stream.resultId,
      searchDegraded: Boolean(payload.search_degraded),
      retrievalDegraded: Boolean(payload.retrieval_degraded),
      searchCacheHit: Boolean(payload.search_cache_hit),
      deepFallback: asString(payload.deep_fallback) ?? null,
    });
  }

  if (event.event === "stream_error") {
    const streamId = asString(payload.stream_id);
    if (!streamId) return state;
    const stream = ensureStream(state, streamId, asString(payload.agent));
    return withStream(state, streamId, {
      ...stream,
      status: "error",
      taskId: asString(payload.task_id) ?? stream.taskId,
      error:
        asError(payload) ?? {
          code: "stream_error",
          message: "生成失败",
          retryable: Boolean(payload.retryable),
        },
    });
  }

  if (event.event === "done") {
    const items = Array.isArray(payload.streams) ? payload.streams : [];
    let next = state;
    for (const item of items) {
      const record = asRecord(item);
      const streamId = asString(record?.stream_id);
      if (!record || !streamId) continue;
      const stream = ensureStream(next, streamId, asString(record.agent));
      next = withStream(next, streamId, {
        ...stream,
        status: record.status === "failed" ? "error" : "done",
        taskId: asString(record.task_id) ?? stream.taskId,
        resultId: asString(record.result_id) ?? stream.resultId,
        error: asError(record.error) ?? stream.error,
      });
    }
    return {
      ...next,
      status: payload.status === "failed" ? "error" : "done",
    };
  }

  if (event.event === "error") {
    return {
      ...state,
      status: "error",
      error:
        asError(payload) ?? {
          code: "stream_error",
          message: "生成失败",
          retryable: Boolean(payload.retryable),
        },
    };
  }

  return state;
}
