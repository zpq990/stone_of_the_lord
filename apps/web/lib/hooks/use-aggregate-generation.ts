"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { StreamError, isApiError } from "@/lib/api/client";
import type { SseEvent } from "@/lib/api/sse";
import { useAuth } from "@/lib/auth/session";
import {
  INITIAL_AGGREGATE_STATE,
  applyStreamTexts,
  reduceAggregateEvent,
  type AggregateState,
  type AggregateStreamError,
} from "@/lib/hooks/aggregate-state";

const RESUME_DELAYS_MS = [300, 600];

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
  const aggregateIdRef = useRef<string | undefined>(undefined);
  const lastEventIdRef = useRef<string | undefined>(undefined);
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
      aggregateIdRef.current = undefined;
      lastEventIdRef.current = undefined;
      setState({ ...INITIAL_AGGREGATE_STATE, status: "streaming" });

      const controller = new AbortController();
      abortRef.current = controller;

      const consume = async (
        source: AsyncGenerator<SseEvent, void, void>,
      ): Promise<boolean> => {
        let terminal = false;
        for await (const event of source) {
          if (runIdRef.current !== runId) return false;
          if (event.id) lastEventIdRef.current = event.id;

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

          if (event.event === "meta") {
            const payload = event.data as { aggregate_id?: string } | null;
            if (payload?.aggregate_id) {
              aggregateIdRef.current = payload.aggregate_id;
            }
          }

          clearTimer();
          if (event.event === "done" || event.event === "error") terminal = true;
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
        return terminal;
      };

      const isResumable = (error: unknown): boolean => {
        if (runIdRef.current !== runId) return false;
        if (controller.signal.aborted) return false;
        if (!aggregateIdRef.current || !lastEventIdRef.current) return false;
        if (error instanceof StreamError) {
          return error.code === "stream_incomplete";
        }
        if (isApiError(error)) return false;
        if (error instanceof Error) {
          return error.name !== "AbortError";
        }
        return false;
      };

      const wait = (delayMs: number) =>
        new Promise<void>((resolve) => {
          const timer = setTimeout(resolve, delayMs);
          controller.signal.addEventListener(
            "abort",
            () => {
              clearTimeout(timer);
              resolve();
            },
            { once: true },
          );
        });

      const resume = async (): Promise<boolean> => {
        const aggregateId = aggregateIdRef.current;
        if (!aggregateId) return false;
        for (const delay of RESUME_DELAYS_MS) {
          await wait(delay);
          if (runIdRef.current !== runId || controller.signal.aborted) {
            return false;
          }
          try {
            return await consume(
              client.stream(`/api/v1/stream/aggregate/${aggregateId}`, {
                method: "GET",
                query: { after: lastEventIdRef.current },
                signal: controller.signal,
              }),
            );
          } catch (error) {
            if (!isResumable(error)) throw error;
          }
        }
        return false;
      };

      try {
        let terminal = false;
        try {
          terminal = await consume(
            client.stream("/api/v1/gateway/dispatch", {
              body: {
                input,
                responseMode: "aggregate",
                intents,
              },
              signal: controller.signal,
            }),
          );
        } catch (error) {
          if (!isResumable(error)) throw error;
          terminal = await resume();
          if (!terminal) throw error;
        }

        if (!terminal && runIdRef.current === runId) {
          terminal = await resume();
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
    aggregateIdRef.current = undefined;
    lastEventIdRef.current = undefined;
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
    aggregateIdRef.current = undefined;
    lastEventIdRef.current = undefined;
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
