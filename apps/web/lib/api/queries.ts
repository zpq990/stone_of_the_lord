"use client";

import {
  useInfiniteQuery,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import type {
  ApiKey,
  ApiKeyCreated,
  ApiKeyList,
  CopywritingPage,
  CopywritingResult,
  CustomerCard,
  CustomerCardCreate,
  CustomerCardPage,
  CustomerCardUpdate,
  FileMetaPage,
  ModelOut,
  OrchestrationRunPage,
  ResearchReport,
  ResearchReportPage,
  RouteRequest,
  RouteResponse,
  SalesActionConfirmResponse,
  SalesActionPlanRequest,
  SalesActionPlanResponse,
  TaskOut,
  TTSOptions,
  VideoJobPage,
  VisitPlan,
  VisitPlanCreate,
  VisitPlanPage,
  VisitPlanUpdate,
  VisitRecord,
  VisitRecordCreate,
  VisitRecordPage,
} from "@/lib/api/aliases";
import { newIdempotencyKey } from "@/lib/api/client";
import type {
  CardFormValues,
  RecordFormValues,
  VisitFormValues,
} from "@/lib/validators";
import { toIsoFromInput } from "@/lib/format";
import { useAuth } from "@/lib/auth/session";

const SALES = "/api/v1/agents/sales";
const AGENTS = "/api/v1/agents";

export interface CardFilters {
  q?: string;
  tag?: string;
  limit?: number;
}

export interface VisitFilters {
  customerId?: string;
  status?: string;
  plannedFrom?: string;
  plannedTo?: string;
  limit?: number;
  enabled?: boolean;
}

export interface RecordFilters {
  customerId?: string;
  visitedFrom?: string;
  visitedTo?: string;
  limit?: number;
}

export function useCardsInfinite(filters: CardFilters = {}) {
  const { client } = useAuth();
  return useInfiniteQuery({
    queryKey: ["cards", "infinite", filters],
    queryFn: ({ pageParam, signal }) =>
      client.get<CustomerCardPage>(`${SALES}/cards`, {
        query: {
          q: filters.q,
          tag: filters.tag,
          limit: filters.limit ?? 20,
          cursor: pageParam ?? undefined,
        },
        signal,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor ?? undefined,
  });
}

export function useVisitsInfinite(filters: VisitFilters = {}) {
  const { client } = useAuth();
  return useInfiniteQuery({
    queryKey: ["visits", "infinite", filters],
    queryFn: ({ pageParam, signal }) =>
      client.get<VisitPlanPage>(`${SALES}/visits`, {
        query: {
          customerId: filters.customerId,
          status: filters.status,
          plannedFrom: filters.plannedFrom,
          plannedTo: filters.plannedTo,
          limit: filters.limit ?? 20,
          cursor: pageParam ?? undefined,
        },
        signal,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor ?? undefined,
    enabled: filters.enabled ?? true,
  });
}

export function useRecordsInfinite(filters: RecordFilters = {}) {
  const { client } = useAuth();
  return useInfiniteQuery({
    queryKey: ["records", "infinite", filters],
    queryFn: ({ pageParam, signal }) =>
      client.get<VisitRecordPage>(`${SALES}/records`, {
        query: {
          customerId: filters.customerId,
          visitedFrom: filters.visitedFrom,
          visitedTo: filters.visitedTo,
          limit: filters.limit ?? 20,
          cursor: pageParam ?? undefined,
        },
        signal,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor ?? undefined,
  });
}

export function useRecentCards() {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["cards", "recent"],
    queryFn: ({ signal }) =>
      client.get<CustomerCardPage>(`${SALES}/cards`, {
        query: { limit: 5 },
        signal,
      }),
  });
}

export function useCustomerOptions() {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["cards", "options"],
    queryFn: ({ signal }) =>
      client.get<CustomerCardPage>(`${SALES}/cards`, {
        query: { limit: 100 },
        signal,
      }),
    staleTime: 60_000,
  });
}

export function useRecentVisits() {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["visits", "recent"],
    queryFn: ({ signal }) =>
      client.get<VisitPlanPage>(`${SALES}/visits`, {
        query: { limit: 5 },
        signal,
      }),
  });
}

export function useRecentRecords() {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["records", "recent"],
    queryFn: ({ signal }) =>
      client.get<VisitRecordPage>(`${SALES}/records`, {
        query: { limit: 5 },
        signal,
      }),
  });
}

export function useCard(id: string | undefined) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["card", id],
    queryFn: ({ signal }) =>
      client.get<CustomerCard>(`${SALES}/cards/${id}`, { signal }),
    enabled: Boolean(id),
  });
}

export function useVisit(id: string | undefined) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["visit", id],
    queryFn: ({ signal }) =>
      client.get<VisitPlan>(`${SALES}/visits/${id}`, { signal }),
    enabled: Boolean(id),
  });
}

export function useCustomerNames(ids: Array<string | null | undefined>) {
  const { client } = useAuth();
  const unique = Array.from(
    new Set(ids.filter((id): id is string => Boolean(id))),
  ).sort();

  return useQuery({
    queryKey: ["customers", unique],
    queryFn: async ({ signal }) => {
      const entries = await Promise.all(
        unique.map(async (id) => {
          try {
            const card = await client.get<CustomerCard>(
              `${SALES}/cards/${id}`,
              { signal },
            );
            return [id, card] as const;
          } catch {
            return [id, null] as const;
          }
        }),
      );
      return Object.fromEntries(entries) as Record<
        string,
        CustomerCard | null
      >;
    },
    enabled: unique.length > 0,
    staleTime: 60_000,
  });
}

export function useCreateCard() {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: CustomerCardCreate) =>
      client.post<CustomerCard>(`${SALES}/cards`, body, {
        idempotencyKey: newIdempotencyKey(),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["cards"] });
    },
  });
}

export function useUpdateCard(id: string) {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: CustomerCardUpdate) =>
      client.patch<CustomerCard>(`${SALES}/cards/${id}`, body),
    onSuccess: (card) => {
      queryClient.setQueryData(["card", id], card);
      void queryClient.invalidateQueries({ queryKey: ["cards"] });
    },
  });
}

export function useCreateVisit() {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: VisitPlanCreate) =>
      client.post<VisitPlan>(`${SALES}/visits`, body, {
        idempotencyKey: newIdempotencyKey(),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["visits"] });
    },
  });
}

export function useUpdateVisit(id: string) {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: VisitPlanUpdate) =>
      client.patch<VisitPlan>(`${SALES}/visits/${id}`, body),
    onSuccess: (visit) => {
      queryClient.setQueryData(["visit", id], visit);
      void queryClient.invalidateQueries({ queryKey: ["visits"] });
    },
  });
}

export function useCreateRecord() {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: VisitRecordCreate) =>
      client.post<VisitRecord>(`${SALES}/records`, body, {
        idempotencyKey: newIdempotencyKey(),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["records"] });
      void queryClient.invalidateQueries({ queryKey: ["visits"] });
    },
  });
}

export function useRoute() {
  const { client } = useAuth();
  return useMutation({
    mutationFn: (body: RouteRequest) =>
      client.post<RouteResponse>("/api/v1/gateway/route", body),
  });
}

export function usePlanSalesAction() {
  const { client } = useAuth();
  return useMutation({
    mutationFn: (body: SalesActionPlanRequest) =>
      client.post<SalesActionPlanResponse>(
        `${SALES}/actions/plan`,
        body,
      ),
  });
}

export function useConfirmSalesAction() {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ actionId }: { actionId: string }) =>
      client.post<SalesActionConfirmResponse>(
        `${SALES}/actions/${actionId}/confirm`,
        {},
        { idempotencyKey: newIdempotencyKey() },
      ),
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: ["cards"] });
      if (result.action === "create_visit") {
        void queryClient.invalidateQueries({ queryKey: ["visits"] });
      }
      if (result.action === "create_record") {
        void queryClient.invalidateQueries({ queryKey: ["records"] });
        void queryClient.invalidateQueries({ queryKey: ["visits"] });
      }
    },
  });
}

export function useCancelSalesAction() {
  const { client } = useAuth();
  return useMutation({
    mutationFn: ({ actionId }: { actionId: string }) =>
      client.post<{ status: string }>(
        `${SALES}/actions/${actionId}/cancel`,
        {},
      ),
  });
}

export function useApiKeys() {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["apikeys"],
    queryFn: ({ signal }) =>
      client.get<ApiKeyList>("/api/v1/apikeys", {
        query: { limit: 100 },
        signal,
      }),
  });
}

export function useCreateApiKey() {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (name: string) =>
      client.post<ApiKeyCreated>("/api/v1/apikeys", { name }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["apikeys"] });
    },
  });
}

export function useRevokeApiKey() {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      client.post<void>(`/api/v1/apikeys/${id}/revoke`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["apikeys"] });
    },
  });
}

export function useRotateApiKey() {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      client.post<ApiKeyCreated>(`/api/v1/apikeys/${id}/rotate`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["apikeys"] });
    },
  });
}

export interface ResearchFilters {
  q?: string;
  limit?: number;
}

export interface CopywritingFilters {
  q?: string;
  limit?: number;
}

export function useModels() {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["models"],
    queryFn: ({ signal }) =>
      client.get<ModelOut[]>("/api/v1/models", { signal }),
    staleTime: 5 * 60_000,
  });
}

export function useTTSOptions() {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["video", "tts-options"],
    queryFn: ({ signal }) =>
      client.get<TTSOptions>("/api/v1/agents/video/tts/options", { signal }),
    staleTime: 5 * 60_000,
  });
}

export function useResearchInfinite(filters: ResearchFilters = {}) {
  const { client } = useAuth();
  return useInfiniteQuery({
    queryKey: ["research", "infinite", filters],
    queryFn: ({ pageParam, signal }) =>
      client.get<ResearchReportPage>(`${AGENTS}/research`, {
        query: {
          q: filters.q,
          limit: filters.limit ?? 10,
          cursor: pageParam ?? undefined,
        },
        signal,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor ?? undefined,
  });
}

export function useResearchReport(id: string | undefined) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["research", "detail", id],
    queryFn: ({ signal }) =>
      client.get<ResearchReport>(`${AGENTS}/research/${id}`, { signal }),
    enabled: Boolean(id),
  });
}

export function useRecentResearch() {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["research", "recent"],
    queryFn: ({ signal }) =>
      client.get<ResearchReportPage>(`${AGENTS}/research`, {
        query: { limit: 5 },
        signal,
      }),
  });
}

export function useCopywritingInfinite(filters: CopywritingFilters = {}) {
  const { client } = useAuth();
  return useInfiniteQuery({
    queryKey: ["copywriting", "infinite", filters],
    queryFn: ({ pageParam, signal }) =>
      client.get<CopywritingPage>(`${AGENTS}/copywriting`, {
        query: {
          q: filters.q,
          limit: filters.limit ?? 10,
          cursor: pageParam ?? undefined,
        },
        signal,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor ?? undefined,
  });
}

export function useCopywritingDetail(id: string | undefined) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["copywriting", "detail", id],
    queryFn: ({ signal }) =>
      client.get<CopywritingResult>(`${AGENTS}/copywriting/${id}`, { signal }),
    enabled: Boolean(id),
  });
}

export function useRecentCopywriting() {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["copywriting", "recent"],
    queryFn: ({ signal }) =>
      client.get<CopywritingPage>(`${AGENTS}/copywriting`, {
        query: { limit: 5 },
        signal,
      }),
  });
}

export function useTask(id: string | undefined) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["task", id],
    queryFn: ({ signal }) =>
      client.get<TaskOut>(`/api/v1/tasks/${id}`, { signal }),
    enabled: Boolean(id),
    staleTime: 0,
  });
}

export interface VideoJobFilters {
  status?: string;
  q?: string;
  limit?: number;
}

export function useVideoJobsInfinite(filters: VideoJobFilters = {}) {
  const { client } = useAuth();
  return useInfiniteQuery({
    queryKey: ["video", "infinite", filters],
    queryFn: ({ pageParam, signal }) =>
      client.get<VideoJobPage>("/api/v1/agents/video/jobs", {
        query: {
          status: filters.status,
          q: filters.q,
          limit: filters.limit ?? 10,
          cursor: pageParam ?? undefined,
        },
        signal,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor ?? undefined,
  });
}

export function useRecentVideoJobs() {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["video", "recent"],
    queryFn: ({ signal }) =>
      client.get<VideoJobPage>("/api/v1/agents/video/jobs", {
        query: { limit: 5 },
        signal,
      }),
  });
}

export interface OrchestrationRunFilters {
  status?: string;
  q?: string;
  limit?: number;
}

export function useOrchestrationRunsInfinite(filters: OrchestrationRunFilters = {}) {
  const { client } = useAuth();
  return useInfiniteQuery({
    queryKey: ["orchestration", "infinite", filters],
    queryFn: ({ pageParam, signal }) =>
      client.get<OrchestrationRunPage>("/api/v1/agents/orchestration/runs", {
        query: {
          status: filters.status,
          q: filters.q,
          limit: filters.limit ?? 10,
          cursor: pageParam ?? undefined,
        },
        signal,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor ?? undefined,
  });
}

export function useCardsByIds(ids: string[]) {
  const { client } = useAuth();
  return useQueries({
    queries: ids.map((id) => ({
      queryKey: ["cards", "detail", id],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        client.get<CustomerCard>(`${SALES}/cards/${id}`, { signal }),
      enabled: Boolean(id),
    })),
  });
}

export function useMaterialsInfinite(
  type: "image" | "audio" | "video" | "text" | "document",
  limit = 24,
  enabled = true,
) {
  const { client } = useAuth();
  return useInfiniteQuery({
    queryKey: ["materials", "infinite", type, limit],
    queryFn: ({ pageParam, signal }) =>
      client.get<FileMetaPage>("/api/v1/files", {
        query: { type, limit, cursor: pageParam ?? undefined },
        signal,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor ?? undefined,
    enabled,
  });
}

export function useRecordsForCustomers(customerIds: string[], limit = 20) {
  const { client } = useAuth();
  return useQueries({
    queries: customerIds.map((customerId) => ({
      queryKey: ["records", "picker", customerId],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        client.get<VisitRecordPage>(`${SALES}/records`, {
          query: { customerId, limit },
          signal,
        }),
      enabled: Boolean(customerId),
    })),
  });
}

function parseTags(value: string): string[] {
  return value
    .split(/[,，\s]+/)
    .map((tag) => tag.trim())
    .filter(Boolean);
}

export function cardValuesToCreate(values: CardFormValues): CustomerCardCreate {
  return {
    name: values.name.trim(),
    company: values.company || undefined,
    title: values.title || undefined,
    phone: values.phone || undefined,
    wechat: values.wechat || undefined,
    email: values.email || undefined,
    address: values.address || undefined,
    tags: parseTags(values.tags),
    remark: values.remark || undefined,
    source: "manual",
  };
}

export function cardValuesToUpdate(
  values: CardFormValues,
  version: number,
): CustomerCardUpdate {
  return {
    version,
    name: values.name.trim(),
    company: values.company,
    title: values.title,
    phone: values.phone,
    wechat: values.wechat,
    email: values.email,
    address: values.address,
    tags: parseTags(values.tags),
    remark: values.remark,
  };
}

export function visitValuesToCreate(values: VisitFormValues): VisitPlanCreate {
  return {
    customerId: values.customerId,
    plannedAt: toIsoFromInput(values.plannedAt) ?? values.plannedAt,
    location: values.location || undefined,
    purpose: values.purpose || undefined,
  };
}

export function visitValuesToUpdate(
  values: VisitFormValues,
  version: number,
): VisitPlanUpdate {
  return {
    version,
    plannedAt: toIsoFromInput(values.plannedAt) ?? values.plannedAt,
    location: values.location,
    purpose: values.purpose,
  };
}

export function recordValuesToCreate(
  values: RecordFormValues,
): VisitRecordCreate {
  return {
    customerId: values.customerId,
    planId: values.planId || undefined,
    visitedAt: toIsoFromInput(values.visitedAt),
    content: values.content.trim(),
    result: values.result || undefined,
    nextActions: values.nextActions
      ? values.nextActions
          .split("\n")
          .map((action) => action.trim())
          .filter(Boolean)
      : [],
    attachments: [],
  };
}

export type { ApiKey };
