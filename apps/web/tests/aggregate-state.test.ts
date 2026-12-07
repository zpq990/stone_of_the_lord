import { describe, expect, it } from "vitest";

import type { SseEvent } from "@/lib/api/sse";
import {
  INITIAL_AGGREGATE_STATE,
  applyStreamTexts,
  reduceAggregateEvent,
} from "@/lib/hooks/aggregate-state";

function event(name: string, data: unknown): SseEvent {
  return { event: name, data };
}

const META = event("meta", {
  mode: "aggregate",
  streams: [
    {
      stream_id: "research",
      agent: "research",
      task_id: "task-r",
      model: "mock",
      status: "running",
    },
    {
      stream_id: "copywriting",
      agent: "copywriting",
      task_id: "task-c",
      model: "mock",
      status: "running",
    },
  ],
});

describe("reduceAggregateEvent", () => {
  it("initializes two streams from meta", () => {
    const state = reduceAggregateEvent(INITIAL_AGGREGATE_STATE, META);
    expect(state.status).toBe("streaming");
    expect(state.order).toEqual(["research", "copywriting"]);
    expect(state.streams.research.taskId).toBe("task-r");
    expect(state.streams.copywriting.model).toBe("mock");
  });

  it("appends tokens per stream and ignores pings", () => {
    let state = reduceAggregateEvent(INITIAL_AGGREGATE_STATE, META);
    state = reduceAggregateEvent(
      state,
      event("token", { stream_id: "research", delta: "A" }),
    );
    state = reduceAggregateEvent(
      state,
      event("token", { stream_id: "copywriting", delta: "B" }),
    );
    state = reduceAggregateEvent(
      state,
      event("token", { stream_id: "research", delta: "C" }),
    );
    expect(state.streams.research.text).toBe("AC");
    expect(state.streams.copywriting.text).toBe("B");

    const afterPing = reduceAggregateEvent(state, event("ping", {}));
    expect(afterPing).toBe(state);
  });

  it("marks a single stream failed without ending the other", () => {
    let state = reduceAggregateEvent(INITIAL_AGGREGATE_STATE, META);
    state = reduceAggregateEvent(
      state,
      event("stream_done", {
        stream_id: "research",
        result_id: "result-r",
        task_id: "task-r",
      }),
    );
    state = reduceAggregateEvent(
      state,
      event("stream_error", {
        stream_id: "copywriting",
        code: "upstream_error",
        message: "boom",
        retryable: true,
      }),
    );

    expect(state.streams.research.status).toBe("done");
    expect(state.streams.research.resultId).toBe("result-r");
    expect(state.streams.copywriting.status).toBe("error");
    expect(state.streams.copywriting.error?.code).toBe("upstream_error");
    expect(state.status).toBe("streaming");
  });

  it("uses done summaries for the final status", () => {
    let state = reduceAggregateEvent(INITIAL_AGGREGATE_STATE, META);
    state = reduceAggregateEvent(
      state,
      event("done", {
        mode: "aggregate",
        status: "partial",
        streams: [
          {
            stream_id: "research",
            task_id: "task-r",
            result_id: "result-r",
            status: "completed",
          },
          {
            stream_id: "copywriting",
            task_id: "task-c",
            status: "failed",
            error: { code: "upstream_error", message: "boom" },
          },
        ],
      }),
    );

    expect(state.status).toBe("done");
    expect(state.streams.research.status).toBe("done");
    expect(state.streams.copywriting.status).toBe("error");
  });

  it("marks all-failed done as an overall error", () => {
    const state = reduceAggregateEvent(
      reduceAggregateEvent(INITIAL_AGGREGATE_STATE, META),
      event("done", {
        mode: "aggregate",
        status: "failed",
        streams: [
          { stream_id: "research", status: "failed" },
          { stream_id: "copywriting", status: "failed" },
        ],
      }),
    );
    expect(state.status).toBe("error");
  });

  it("keeps the previous state for unknown events", () => {
    const state = reduceAggregateEvent(INITIAL_AGGREGATE_STATE, META);
    expect(reduceAggregateEvent(state, event("status", {}))).toBe(state);
  });

  it("merges a replay meta without dropping stream progress", () => {
    let state = reduceAggregateEvent(INITIAL_AGGREGATE_STATE, META);
    state = reduceAggregateEvent(
      state,
      event("token", { stream_id: "research", delta: "A" }),
    );
    state = reduceAggregateEvent(
      state,
      event("stream_done", {
        stream_id: "research",
        task_id: "task-r",
        result_id: "result-r",
      }),
    );

    const merged = reduceAggregateEvent(
      state,
      event("meta", {
        mode: "aggregate",
        aggregate_id: "agg-1",
        streams: (META.data as { streams: unknown }).streams,
      }),
    );

    expect(merged.aggregateId).toBe("agg-1");
    expect(merged.status).toBe("streaming");
    expect(merged.streams.research.text).toBe("A");
    expect(merged.streams.research.status).toBe("done");
    expect(merged.streams.research.resultId).toBe("result-r");
    expect(merged.order).toEqual(["research", "copywriting"]);
  });
});

describe("applyStreamTexts", () => {
  it("replaces buffered text without changing statuses", () => {
    const state = reduceAggregateEvent(INITIAL_AGGREGATE_STATE, META);
    const next = applyStreamTexts(state, { research: "hello" });
    expect(next.streams.research.text).toBe("hello");
    expect(next.streams.research.status).toBe("running");
    expect(next.streams.copywriting.text).toBe("");
  });
});
