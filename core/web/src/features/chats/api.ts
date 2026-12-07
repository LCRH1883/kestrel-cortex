import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import type {
  ChatDetail,
  ChatSettings,
  ChatSourceSummary,
  MessagePage,
  OriginalLines,
  PreviewResult,
} from "./types";

/** Which parse of which version is open: `v` and `gen` come straight from the URL. */
export interface ChatRef {
  code: string;
  label: string;
  v?: number;
  gen?: number;
}

const PAGE = 200;

function qs(params: Record<string, string | number | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, val] of Object.entries(params)) if (val != null && val !== "") p.set(k, String(val));
  const s = p.toString();
  return s ? `?${s}` : "";
}

const base = (code: string, label: string) => `proceedings/${code}/chats/${encodeURIComponent(label)}`;

export const chatKeys = {
  all: (code: string) => ["chats", code] as const,
  list: (code: string) => ["chats", code, "list"] as const,
  source: (code: string, label: string) => ["chats", code, label] as const,
  detail: (r: ChatRef) => ["chats", r.code, r.label, "detail", r.v ?? null, r.gen ?? null] as const,
};

export function useChatSources(code: string) {
  return useQuery({
    queryKey: chatKeys.list(code),
    queryFn: () => api<{ sources: ChatSourceSummary[] }>(`proceedings/${code}/chats`),
    // A new import is read in the background: keep the list fresh until every source is read.
    refetchInterval: (q) => (q.state.data?.sources.some((s) => s.status === "pending") ? 3000 : false),
  });
}

/** Source detail. Polls while a parse is queued or running (after Save, or right after import). */
export function useChatDetail(r: ChatRef, enabled = true) {
  return useQuery({
    queryKey: chatKeys.detail(r),
    queryFn: () => api<ChatDetail>(`${base(r.code, r.label)}${qs({ v: r.v, gen: r.gen })}`),
    enabled: enabled && !!r.label,
    refetchInterval: (q) => (q.state.data?.pending || q.state.data?.status === "pending" ? 2000 : false),
  });
}

export interface MessageFilter {
  q?: string;
  sender?: string;
}

type PageParam = { after: number } | { before: number } | { around: number };

/**
 * Keyset pages of one parse, loaded in both directions from `anchor` (a seq; none = the start).
 * `generation` is part of the key so a finished re-parse reloads the list.
 */
export function useChatMessages(r: ChatRef, generation: number | null | undefined, filter: MessageFilter, anchor?: number) {
  return useInfiniteQuery({
    queryKey: [...chatKeys.source(r.code, r.label), "messages", r.v ?? null, r.gen ?? generation ?? null, filter.q ?? "", filter.sender ?? "", anchor ?? null],
    enabled: !!r.label && generation != null,
    initialPageParam: (anchor ? { around: anchor } : { after: 0 }) as PageParam,
    queryFn: ({ pageParam }) =>
      api<MessagePage>(
        `${base(r.code, r.label)}/messages${qs({
          v: r.v,
          gen: r.gen,
          q: filter.q,
          sender: filter.sender,
          limit: PAGE,
          ...pageParam,
        })}`,
      ),
    getNextPageParam: (last): PageParam | undefined => {
      const end = last.messages[last.messages.length - 1];
      return last.has_after && end ? { after: end.seq } : undefined;
    },
    getPreviousPageParam: (first): PageParam | undefined => {
      const start = first.messages[0];
      return first.has_before && start ? { before: start.seq } : undefined;
    },
  });
}

/** One message by seq, for when the selected one is not in the loaded (or filtered) list. */
export function useChatMessage(r: ChatRef, generation: number | null | undefined, seq: number | undefined, enabled: boolean) {
  return useQuery({
    queryKey: [...chatKeys.source(r.code, r.label), "message", r.v ?? null, r.gen ?? generation ?? null, seq ?? null],
    enabled: enabled && !!r.label && seq != null && generation != null,
    queryFn: async () => {
      const page = await api<MessagePage>(`${base(r.code, r.label)}/messages${qs({ v: r.v, gen: r.gen, around: seq, limit: 1 })}`);
      return page.messages.find((m) => m.seq === seq) ?? null;
    },
  });
}

/** Lines of the original file exactly as stored, 1-based inclusive. */
export function useOriginalLines(r: ChatRef, from: number, to: number, enabled: boolean) {
  return useQuery({
    queryKey: [...chatKeys.source(r.code, r.label), "original", r.v ?? null, from, to],
    enabled,
    queryFn: () => api<OriginalLines>(`${base(r.code, r.label)}/original${qs({ v: r.v, from, to })}`),
    staleTime: Infinity, // the original never changes
  });
}

export function useSaveSettings(r: ChatRef) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Partial<ChatSettings>) =>
      api<ChatDetail>(`${base(r.code, r.label)}/settings${qs({ v: r.v })}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      }),
    onSuccess: (detail) => {
      // The response describes the current parse; a viewed older generation keeps its own entry.
      client.setQueryData(chatKeys.detail({ ...r, gen: undefined }), detail);
      client.invalidateQueries({ queryKey: chatKeys.list(r.code) });
    },
  });
}

export function usePreview(r: ChatRef) {
  return useMutation({
    mutationFn: (body: Partial<ChatSettings>) =>
      api<PreviewResult>(`${base(r.code, r.label)}/preview${qs({ v: r.v })}`, {
        method: "POST",
        body: JSON.stringify(body),
      }),
  });
}
