"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { StreamError, isApiError } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/session";
import {
  INITIAL_AGGREGATE_STATE,
  applyStreamTexts,
  reduceAggregateEvent,
  type AggregateState,
  type AggregateStreamError,
} from "@/lib/hooks/aggregate-state";

function toAggregateError(error: unknown): AggregateStreamError {
  if (error instanceof StreamError) {
    return {
      code: error.code,
      message: error.message,
      retryable: error.retryable,
    };
  }
  if (isApiError(error)) {
    return {
      code: error.code,
      message:
        error.code === "rate_limited"
          ? "并发生成数已满，请等待当前任务完成或减少并行项"
          : error.message || "生成失败",
    };
  }
  return { code: "unknown_error", message: "生成失败，请稍后重试" };
}

export function useAggregateGeneration() {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const [state, setState] = useState<AggregateState>(INITIAL_AGGREGATE_STATE);

  const runIdRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const textsRef = useRef<Record<string, string>>({});
  const busyRef = useRef(false);

  const clearTimer = useCallback(() => {
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const scheduleFlush = useCallback(
    (runId: number) => {
      if (timerRef.current) return;
      timerRef.current = setTimeout(() => {
        timerRef.current = null;
        if (runIdRef.current !== runId) return;
        setState((current) => applyStreamTexts(current, textsRef.current));
      }, 50);
    },
    [],
  );

  const start = useCallback(
    async (input: string, intents: string[]) => {
      if (busyRef.current) return;

      busyRef.current = true;
      const runId = ++runIdRef.current;
      textsRef.current = {};
      setState({ ...INITIAL_AGGREGATE_STATE, status: "streaming" });

      const controller = new AbortController();
      abortRef.current = controller;
      let terminal = false;

      try {
        for await (const event of client.stream("/api/v1/gateway/dispatch", {
          body: {
            input,
            responseMode: "aggregate",
            intents,
          },
          signal: controller.signal,
        })) {
          if (runIdRef.current !== runId) return;

          if (event.event === "token") {
            const payload = event.data as {
              stream_id?: string;
              delta?: string;
            } | null;
            if (payload?.stream_id && payload.delta) {
              textsRef.current[payload.stream_id] =
                (textsRef.current[payload.stream_id] ?? "") + payload.delta;
              scheduleFlush(runId);
            }
            continue;
          }

          clearTimer();
          if (event.event === "done") terminal = true;
          setState((current) =>
            reduceAggregateEvent(
              applyStreamTexts(current, textsRef.current),
              event,
            ),
          );
          if (event.event === "done") {
            void queryClient.invalidateQueries({ queryKey: ["research"] });
            void queryClient.invalidateQueries({ queryKey: ["copywriting"] });
          }
        }

        if (!terminal && runIdRef.current === runId) {
          setState((current) => ({
            ...applyStreamTexts(current, textsRef.current),
            status: "error",
            error: {
              code: "stream_incomplete",
              message: "连接中断，请查看历史结果",
            },
          }));
        }
      } catch (error) {
        if (runIdRef.current !== runId) return;
        if (controller.signal.aborted) return;
        if (error instanceof Error && error.name === "AbortError") return;
        setState((current) => ({
          ...applyStreamTexts(current, textsRef.current),
          status: "error",
          error: toAggregateError(error),
        }));
      } finally {
        if (runIdRef.current === runId) {
          abortRef.current = null;
          busyRef.current = false;
        }
      }
    },
    [clearTimer, client, queryClient, scheduleFlush],
  );

  const cancel = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    clearTimer();
    runIdRef.current += 1;
    busyRef.current = false;
    setState((current) => {
      const withText = applyStreamTexts(current, textsRef.current);
      textsRef.current = {};
      const streams = Object.fromEntries(
        Object.entries(withText.streams).map(([streamId, stream]) => [
          streamId,
          stream.status === "running"
            ? { ...stream, status: "detached" as const }
            : stream,
        ]),
      );
      return { ...withText, status: "cancelled", streams };
    });
  }, [clearTimer]);

  const reset = useCallback(() => {
    runIdRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
    clearTimer();
    textsRef.current = {};
    busyRef.current = false;
    setState(INITIAL_AGGREGATE_STATE);
  }, [clearTimer]);

  useEffect(() => {
    return () => {
      runIdRef.current += 1;
      abortRef.current?.abort();
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, []);

  return {
    ...state,
    start,
    cancel,
    reset,
    isBusy: state.status === "streaming",
  };
}
