import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@caseorg/api-client/api";
import { chatKeys } from "../api";
import type {
  ClockState,
  DensityResponse,
  Origin,
  SearchResult,
  TimelinePage,
  TimelineView,
  TimelineViewInput,
} from "./types";

const PAGE = 300;

function qs(params: Record<string, string | number | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, val] of Object.entries(params)) if (val != null && val !== "") p.set(k, String(val));
  const s = p.toString();
  return s ? `?${s}` : "";
}

const P = (code: string) => `proceedings/${code}/chats`;

/** An error's words, including a field error such as {"columns": ["…"]}. */
export function errorText(e: unknown): string {
  if (e instanceof ApiError && e.data && !e.data.detail) {
    const first = Object.values(e.data).flat()[0];
    if (typeof first === "string") return first;
  }
  return e instanceof Error ? e.message : String(e);
}

export const timelineKeys = {
  all: (code: string) => [...chatKeys.all(code), "timeline"] as const,
  window: (code: string, sources: string, origin: Origin, layers = "", reveal = "", scopeOpen = "") =>
    [...timelineKeys.all(code), "window", sources, origin, layers, reveal, scopeOpen] as const,
  density: (code: string, sources: string, tz: string) => [...timelineKeys.all(code), "density", sources, tz] as const,
  search: (code: string, sources: string, q: string) => [...timelineKeys.all(code), "search", sources, q] as const,
  views: (code: string) => [...chatKeys.all(code), "views"] as const,
  clock: (code: string, label: string) => [...chatKeys.source(code, label), "clock"] as const,
};

type PageParam = { around: string } | { around_msg: string } | { after: string } | { before: string } | null;

/**
 * The merged stream of the chats in `sources` (labels in column order), loaded in both
 * directions from `origin`. A new origin is a new window (a jump); the old one stays cached.
 * `layers`: the translation layer shown per column ("12,,7", see layerChoice.ts), "" for none.
 * `reveal`: ids of private imports' sections shown message by message ("4,9"); the others are folded bars.
 * `scopeOpen`: keys of the case scope's out-of-scope stretches shown message by message; the others are folded.
 */
export function useTimeline(code: string, sources: string[], origin: Origin, layers = "", reveal = "", scopeOpen = "") {
  const key = sources.join(",");
  const first: PageParam = !origin ? null : "at" in origin ? { around: origin.at } : { around_msg: origin.msg };
  return useInfiniteQuery({
    queryKey: timelineKeys.window(code, key, origin, layers, reveal, scopeOpen),
    enabled: sources.length > 0,
    initialPageParam: first as PageParam,
    queryFn: ({ pageParam }) => api<TimelinePage>(`${P(code)}/timeline${qs({ sources: key, layers, reveal, scope_open: scopeOpen, limit: PAGE, ...pageParam })}`),
    getNextPageParam: (last): PageParam | undefined =>
      last.has_after && last.after_cursor ? { after: last.after_cursor } : undefined,
    getPreviousPageParam: (head): PageParam | undefined =>
      head.has_before && head.before_cursor ? { before: head.before_cursor } : undefined,
    // Bounded window: pages far from the view are dropped and load again on the way back.
    maxPages: 8,
  });
}

/** Per-day message counts per column, in the display zone. */
export function useDensity(code: string, sources: string[], tz: string) {
  const key = sources.join(",");
  return useQuery({
    queryKey: timelineKeys.density(code, key, tz),
    enabled: sources.length > 0 && !!tz,
    queryFn: () => api<DensityResponse>(`${P(code)}/density${qs({ sources: key, tz, bucket: "day" })}`),
  });
}

export function useTimelineSearch(code: string, sources: string[], q: string) {
  const key = sources.join(",");
  return useQuery({
    queryKey: timelineKeys.search(code, key, q),
    enabled: sources.length > 0 && q.length >= 2,
    queryFn: () => api<SearchResult>(`${P(code)}/timeline/search${qs({ sources: key, q, limit: 100 })}`),
  });
}

export function useTimelineViews(code: string) {
  return useQuery({
    queryKey: timelineKeys.views(code),
    queryFn: () => api<{ views: TimelineView[] }>(`${P(code)}/views`),
  });
}

export function useSaveView(code: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: Partial<TimelineViewInput> & { id?: number }) =>
      api<TimelineView>(id ? `${P(code)}/views/${id}` : `${P(code)}/views`, {
        method: id ? "PATCH" : "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: timelineKeys.views(code) }),
  });
}

export function useDeleteView(code: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api<void>(`${P(code)}/views/${id}`, { method: "DELETE" }),
    onSuccess: () => client.invalidateQueries({ queryKey: timelineKeys.views(code) }),
  });
}

/** A chat's clock correction: current offset and the log of changes, newest first. */
export function useClock(code: string, label: string | undefined) {
  return useQuery({
    queryKey: timelineKeys.clock(code, label ?? ""),
    enabled: !!label,
    queryFn: () => api<ClockState>(`${P(code)}/${encodeURIComponent(label!)}/clock`),
  });
}

export function useSetClock(code: string, label: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { offset_seconds: number; reason: string }) =>
      api<ClockState>(`${P(code)}/${encodeURIComponent(label)}/clock`, { method: "POST", body: JSON.stringify(body) }),
    onSuccess: (state) => {
      client.setQueryData(timelineKeys.clock(code, label), state);
      // The offset moves this chat's messages in the merged order, its coverage and the counts.
      client.invalidateQueries({ queryKey: timelineKeys.all(code) });
      client.invalidateQueries({ queryKey: chatKeys.list(code) });
    },
  });
}
