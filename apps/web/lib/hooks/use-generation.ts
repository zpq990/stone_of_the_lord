"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import type { TaskOut } from "@/lib/api/aliases";
import { ApiError, StreamError, isApiError } from "@/lib/api/client";
import type { SseEvent } from "@/lib/api/sse";
import { useAuth } from "@/lib/auth/session";

export type GenerationStatus =
  | "idle"
  | "streaming"
  | "done"
  | "error"
  | "cancelled";

export type GenerationIntent = "research" | "copywriting";

export interface GenerationMeta {
  taskId?: string;
  model?: string;
  type?: string;
}

export interface GenerationError {
  code: string;
  message: string;
  retryable?: boolean;
  retryAfterSeconds?: number;
  allowed?: string[];
  traceId?: string;
}

export interface GenerationState {
  status: GenerationStatus;
  text: string;
  meta: GenerationMeta;
  resultId?: string;
  searchDegraded?: boolean;
  retrievalDegraded?: boolean;
  searchCacheHit?: boolean;
  deepFallback?: string | null;
  error: GenerationError | null;
  background: boolean;
  backgroundResultId?: string;
  backgroundCancelled?: boolean;
  backgroundCancelError?: string;
}

const INITIAL: GenerationState = {
  status: "idle",
  text: "",
  meta: {},
  error: null,
  background: false,
};

const ENDPOINTS: Record<GenerationIntent, string> = {
  research: "/api/v1/agents/research",
  copywriting: "/api/v1/agents/copywriting",
};

const RESUME_DELAYS_MS = [300, 600];

function extractAllowed(details: unknown): string[] | undefined {
  if (!details || typeof details !== "object") return undefined;
  const allowed = (details as { allowed?: unknown }).allowed;
  return Array.isArray(allowed) ? allowed.map(String) : undefined;
}

function firstValidationMessage(details: unknown): string | undefined {
  if (!Array.isArray(details) || details.length === 0) return undefined;
  const first = details[0] as { message?: unknown };
  return typeof first?.message === "string" ? first.message : undefined;
}

function toGenerationError(error: unknown): GenerationError {
  if (error instanceof StreamError) {
    return {
      code: error.code,
      message: error.message,
      retryable: error.retryable,
      traceId: error.traceId,
    };
  }

  if (isApiError(error)) {
    const message =
      firstValidationMessage(error.details) ?? error.message ?? "生成失败";
    const retryAfterSeconds =
      error.retryAfterSeconds ??
      (error.code === "rate_limited" ? 30 : undefined);
    return {
      code: error.code,
      message,
      retryAfterSeconds,
      allowed: extractAllowed(error.details),
      traceId: error.traceId,
    };
  }

  return { code: "unknown_error", message: "生成失败，请稍后重试" };
}

export function useGeneration(intent: GenerationIntent) {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const [state, setState] = useState<GenerationState>(INITIAL);
  const [cancellingBackground, setCancellingBackground] = useState(false);

  const runIdRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const flushTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pollSleepRef = useRef<(() => void) | null>(null);
  const textRef = useRef("");
  const metaRef = useRef<GenerationMeta>({});
  const lastEventIdRef = useRef<string | undefined>(undefined);
  const busyRef = useRef(false);
  const backgroundRef = useRef(false);

  const clearFlushTimer = useCallback(() => {
    if (flushTimerRef.current) {
      clearTimeout(flushTimerRef.current);
      flushTimerRef.current = null;
    }
  }, []);

  const flushText = useCallback((runId: number) => {
    if (runIdRef.current !== runId) return;
    setState((current) => ({ ...current, text: textRef.current }));
  }, []);

  const scheduleFlush = useCallback(
    (runId: number) => {
      if (flushTimerRef.current) return;
      flushTimerRef.current = setTimeout(() => {
        flushTimerRef.current = null;
        flushText(runId);
      }, 50);
    },
    [flushText],
  );

  const pollTask = useCallback(
    async (taskId: string, runId: number) => {
      for (let attempt = 0; attempt < 200; attempt += 1) {
        if (runIdRef.current !== runId) return;
        await new Promise<void>((resolve) => {
          pollSleepRef.current = resolve;
          pollTimerRef.current = setTimeout(() => {
            pollSleepRef.current = null;
            resolve();
          }, 3000);
        });
        if (runIdRef.current !== runId) return;

        try {
          const task = await client.get<TaskOut>(`/api/v1/tasks/${taskId}`);
          if (runIdRef.current !== runId) return;

          if (task.status === "completed") {
            const result = task.result as { resultId?: string } | null;
            backgroundRef.current = false;
            busyRef.current = false;
            setState((current) => ({
              ...current,
              background: false,
              backgroundCancelled: false,
              backgroundResultId: result?.resultId,
            }));
            void queryClient.invalidateQueries({ queryKey: [intent] });
            return;
          }

          if (task.status === "failed") {
            const result = task.result as { error?: string } | null;
            const cancelled = result?.error === "cancelled";
            backgroundRef.current = false;
            busyRef.current = false;
            setState((current) => ({
              ...current,
              background: false,
              status: cancelled ? "cancelled" : current.status,
              backgroundCancelled: cancelled,
              error: cancelled
                ? null
                : {
                    code: "background_failed",
                    message: "后台生成失败，请查看历史或重新生成",
                  },
            }));
            if (cancelled) {
              void queryClient.invalidateQueries({ queryKey: [intent] });
            }
            return;
          }
        } catch {
          // Keep polling through transient network errors.
        }
      }

      if (runIdRef.current === runId) {
        backgroundRef.current = false;
        busyRef.current = false;
        setState((current) => ({
          ...current,
          background: false,
          error: {
            code: "background_timeout",
            message: "后台任务长时间未完成，请稍后在历史中查看",
          },
        }));
      }
    },
    [client, intent, queryClient],
  );

  const start = useCallback(
    async (body: Record<string, unknown>) => {
      if (busyRef.current || backgroundRef.current) return;

      busyRef.current = true;
      const runId = ++runIdRef.current;
      textRef.current = "";
      metaRef.current = {};
      lastEventIdRef.current = undefined;
      setState({ ...INITIAL, status: "streaming" });

      const controller = new AbortController();
      abortRef.current = controller;

      const consume = async (
        source: AsyncGenerator<SseEvent, void, void>,
      ): Promise<boolean> => {
        for await (const event of source) {
          if (runIdRef.current !== runId) return false;
          if (event.id) lastEventIdRef.current = event.id;

          if (event.event === "meta") {
            const meta = event.data as {
              task_id?: string;
              model?: string;
              type?: string;
            } | null;
            if (meta) {
              const next: GenerationMeta = { ...metaRef.current };
              if (meta.task_id) next.taskId = meta.task_id;
              if (meta.model) next.model = meta.model;
              if (meta.type) next.type = meta.type;
              metaRef.current = next;
              setState((current) => ({ ...current, meta: next }));
            }
            continue;
          }

          if (event.event === "token") {
            const token = event.data as { delta?: string } | null;
            if (token?.delta) {
              textRef.current += token.delta;
              scheduleFlush(runId);
            }
            continue;
          }

          if (event.event === "done") {
            const done = event.data as {
              task_id?: string;
              result_id?: string;
              search_degraded?: boolean;
              retrieval_degraded?: boolean;
              search_cache_hit?: boolean;
              deep_fallback?: string | null;
            } | null;
            clearFlushTimer();
            setState((current) => ({
              ...current,
              status: "done",
              text: textRef.current,
              resultId: done?.result_id,
              searchDegraded: Boolean(done?.search_degraded),
              retrievalDegraded: Boolean(done?.retrieval_degraded),
              searchCacheHit: Boolean(done?.search_cache_hit),
              deepFallback: done?.deep_fallback ?? null,
              meta: {
                ...current.meta,
                taskId: done?.task_id ?? current.meta.taskId,
              },
            }));
            void queryClient.invalidateQueries({ queryKey: [intent] });
            return true;
          }
          // `ping` and unknown frames are ignored.
        }
        return false;
      };

      const isResumable = (error: unknown): boolean => {
        if (runIdRef.current !== runId) return false;
        if (controller.signal.aborted) return false;
        if (!metaRef.current.taskId || !lastEventIdRef.current) return false;
        if (error instanceof StreamError) {
          return error.code === "stream_incomplete";
        }
        if (error instanceof ApiError) return false;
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
        const taskId = metaRef.current.taskId;
        if (!taskId) return false;
        for (const delay of RESUME_DELAYS_MS) {
          await wait(delay);
          if (runIdRef.current !== runId || controller.signal.aborted) return false;
          try {
            return await consume(
              client.stream(`/api/v1/stream/${taskId}`, {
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
            client.stream(ENDPOINTS[intent], {
              body,
              signal: controller.signal,
            }),
          );
        } catch (error) {
          if (!isResumable(error)) throw error;
          terminal = await resume();
          if (!terminal) throw error;
        }

        if (!terminal && runIdRef.current === runId) {
          setState((current) => ({
            ...current,
            status: "error",
            text: textRef.current,
            error: {
              code: "stream_incomplete",
              message: "生成连接中断，请查看历史结果",
            },
          }));
        }
      } catch (error) {
        if (runIdRef.current !== runId) return;
        if (controller.signal.aborted) return;
        if (error instanceof Error && error.name === "AbortError") return;

        clearFlushTimer();
        setState((current) => ({
          ...current,
          status: "error",
          text: textRef.current,
          error: toGenerationError(error),
        }));
      } finally {
        if (runIdRef.current === runId) {
          abortRef.current = null;
          if (!backgroundRef.current) busyRef.current = false;
        }
      }
    },
    [clearFlushTimer, client, intent, queryClient, scheduleFlush],
  );

  const cancel = useCallback(() => {
    const taskId = metaRef.current.taskId;
    abortRef.current?.abort();
    clearFlushTimer();
    runIdRef.current += 1;
    const runId = runIdRef.current;

    if (taskId) {
      backgroundRef.current = true;
      busyRef.current = true;
      setState((current) => ({
        ...current,
        status: "cancelled",
        text: textRef.current,
        background: true,
      }));
      void pollTask(taskId, runId);
      return;
    }

    busyRef.current = false;
    setState((current) => ({
      ...current,
      status: "cancelled",
      text: textRef.current,
      background: false,
    }));
  }, [clearFlushTimer, pollTask]);

  const cancelBackground = useCallback(async () => {
    const taskId = metaRef.current.taskId;
    if (!taskId || cancellingBackground) return;
    setCancellingBackground(true);
    setState((current) => ({ ...current, backgroundCancelError: undefined }));
    try {
      const task = await client.post<TaskOut>(`/api/v1/tasks/${taskId}/cancel`, {});
      if (task.status === "failed") {
        const result = task.result as { error?: string } | null;
        const cancelled = result?.error === "cancelled";
        backgroundRef.current = false;
        busyRef.current = false;
        setState((current) => ({
          ...current,
          background: false,
          status: cancelled ? "cancelled" : current.status,
          backgroundCancelled: cancelled,
          error: cancelled
            ? null
            : {
                code: "background_failed",
                message: "后台生成失败，请查看历史或重新生成",
              },
        }));
        if (cancelled) {
          void queryClient.invalidateQueries({ queryKey: [intent] });
        }
      }
    } catch (error) {
      if (!(isApiError(error) && error.code === "conflict")) {
        setState((current) => ({
          ...current,
          backgroundCancelError: toGenerationError(error).message,
        }));
      }
    } finally {
      setCancellingBackground(false);
    }
  }, [cancellingBackground, client, intent, queryClient]);

  const reset = useCallback(() => {
    runIdRef.current += 1;
    abortRef.current?.abort();
    clearFlushTimer();
    if (pollTimerRef.current) {
      clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    pollSleepRef.current?.();
    pollSleepRef.current = null;
    backgroundRef.current = false;
    busyRef.current = false;
    setCancellingBackground(false);
    textRef.current = "";
    metaRef.current = {};
    lastEventIdRef.current = undefined;
    setState(INITIAL);
  }, [clearFlushTimer]);

  useEffect(() => {
    return () => {
      runIdRef.current += 1;
      abortRef.current?.abort();
      if (flushTimerRef.current) clearTimeout(flushTimerRef.current);
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
      pollSleepRef.current?.();
      pollSleepRef.current = null;
    };
  }, []);

  return {
    ...state,
    start,
    cancel,
    cancelBackground,
    cancellingBackground,
    reset,
    isBusy: state.status === "streaming" || state.background,
  };
}
