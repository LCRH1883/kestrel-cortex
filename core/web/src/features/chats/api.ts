import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import type { AiProfile } from "../ai/types";
import type {
  AssistKind,
  AssistRun,
  ChatChanges,
  ChatDetail,
  ChatGroup,
  ChatGroups,
  ChatPeople,
  ChatSettings,
  ChatSourceSummary,
  MessagePage,
  OriginalLines,
  PreviewResult,
  ProfileDetail,
  ProfileSpec,
  SenderMatch,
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
  person?: string;
  /** A language code, "mul" (more than one) or "unknown", as the language detector found it. */
  language?: string;
}

type PageParam = { after: number } | { before: number } | { around: number };

/**
 * Keyset pages of one parse, loaded in both directions from `anchor` (a seq; none = the start).
 * `generation` is part of the key so a finished re-parse reloads the list.
 */
export function useChatMessages(r: ChatRef, generation: number | null | undefined, filter: MessageFilter, anchor?: number) {
  return useInfiniteQuery({
    queryKey: [...chatKeys.source(r.code, r.label), "messages", r.v ?? null, r.gen ?? generation ?? null, filter.q ?? "", filter.sender ?? "", filter.person ?? "", filter.language ?? "", anchor ?? null],
    enabled: !!r.label && generation != null,
    initialPageParam: (anchor ? { around: anchor } : { after: 0 }) as PageParam,
    queryFn: async ({ pageParam }) => {
      const page = await api<MessagePage>(
        `${base(r.code, r.label)}/messages${qs({
          v: r.v,
          gen: r.gen ?? generation,
          q: filter.q,
          sender: filter.sender,
          person: filter.person,
          language: filter.language,
          limit: PAGE,
          ...pageParam,
        })}`,
      );
      if (page.generation !== (r.gen ?? generation)) throw new Error("The reading changed. Reload the chat.");
      return page;
    },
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
      const page = await api<MessagePage>(`${base(r.code, r.label)}/messages${qs({ v: r.v, gen: r.gen ?? generation, around: seq, limit: 1 })}`);
      return page.messages.find((m) => m.seq === seq) ?? null;
    },
  });
}

/** Lines of the original file exactly as stored, 1-based inclusive. */
export function useOriginalLines(r: ChatRef, from: number, to: number, enabled: boolean) {
  return useQuery({
    queryKey: [...chatKeys.source(r.code, r.label), "original", r.v ?? null, r.gen ?? null, from, to],
    enabled,
    queryFn: () => api<OriginalLines>(`${base(r.code, r.label)}/original${qs({ v: r.v, gen: r.gen, from, to })}`),
    staleTime: Infinity, // the original never changes
  });
}

export function useSaveSettings(r: ChatRef) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Partial<ChatSettings> & { reread?: boolean }) =>
      api<ChatDetail>(`${base(r.code, r.label)}/settings${qs({ v: r.v })}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      }),
    onSuccess: (detail) => {
      // The response describes the current parse; a viewed older generation keeps its own entry.
      client.setQueryData(chatKeys.detail({ ...r, gen: undefined }), detail);
      // The open URL may omit the version or pin a generation. Refresh its own
      // detail (including pending state) without overwriting a pinned reading.
      client.invalidateQueries({ queryKey: [...chatKeys.source(r.code, r.label), "detail"] });
      client.invalidateQueries({ queryKey: chatKeys.list(r.code) });
    },
  });
}

export function usePreview(r: ChatRef) {
  return useMutation({
    mutationFn: (body: Partial<ChatSettings> & { spec?: ProfileSpec; full?: boolean }) =>
      api<PreviewResult>(`${base(r.code, r.label)}/preview${qs({ v: r.v })}`, {
        method: "POST",
        body: JSON.stringify(body),
      }),
  });
}

// ------------------------------------------------------------------ format profiles

const profilesKey = ["chat-profiles"] as const;

export function useProfile(key: string) {
  return useQuery({
    queryKey: [...profilesKey, key],
    queryFn: () => api<ProfileDetail>(`chats/profiles/${encodeURIComponent(key)}`),
    enabled: !!key,
  });
}

function useProfilesChanged() {
  const client = useQueryClient();
  return (p: ProfileDetail) => {
    client.setQueryData([...profilesKey, p.key], p);
    client.invalidateQueries({ queryKey: profilesKey });
    // Every chat detail lists the profiles for its Format picker.
    client.invalidateQueries({ queryKey: ["chats"] });
  };
}

export function useDuplicateProfile() {
  const changed = useProfilesChanged();
  return useMutation({
    mutationFn: (body: { source: string; label?: string }) =>
      api<ProfileDetail>("chats/profiles", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: changed,
  });
}

export function useSaveProfile(key: string) {
  const changed = useProfilesChanged();
  return useMutation({
    mutationFn: (body: { label?: string; spec?: ProfileSpec; note?: string }) =>
      api<ProfileDetail>(`chats/profiles/${encodeURIComponent(key)}`, { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: changed,
  });
}

// ------------------------------------------------------------------ names and what moved

export function usePeople(r: ChatRef) {
  return useQuery({
    queryKey: [...chatKeys.source(r.code, r.label), "people", r.v ?? null],
    queryFn: () => api<ChatPeople>(`${base(r.code, r.label)}/people${qs({ v: r.v })}`),
    enabled: !!r.label,
  });
}

export function useSetPerson(r: ChatRef) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; phone: string; display_name: string; party: number | null; new_person?: string; note: string }) =>
      api<ChatPeople>(`${base(r.code, r.label)}/people${qs({ v: r.v })}`, { method: "PUT", body: JSON.stringify(body) }),
    onSuccess: (people) => {
      client.setQueryData([...chatKeys.source(r.code, r.label), "people", r.v ?? null], people);
      // Names show in the messages of this chat and in every side-by-side timeline.
      client.invalidateQueries({ queryKey: chatKeys.source(r.code, r.label) });
      client.invalidateQueries({ queryKey: [...chatKeys.all(r.code), "timeline"] });
    },
  });
}

/** Add a sender's number, account and name to a person of the case, so they are recognised in every chat. */
export function useIdentify(r: ChatRef) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; phone: string; party: number }) =>
      api<ChatPeople & { added: string[] }>(`${base(r.code, r.label)}/people/identify${qs({ v: r.v })}`, {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: chatKeys.all(r.code) }),
  });
}

export function useChanges(r: ChatRef, from: number | null, to: number | null, enabled: boolean) {
  return useQuery({
    queryKey: [...chatKeys.source(r.code, r.label), "changes", r.v ?? null, from, to],
    queryFn: () => api<ChatChanges>(`${base(r.code, r.label)}/changes${qs({ v: r.v, gen: r.gen, from, to })}`),
    enabled,
    staleTime: 0,
    gcTime: 0,
  });
}

// ------------------------------------------------------------------ AI import assistant

export function useAiProfiles() {
  return useQuery({ queryKey: ["ai-profiles"], queryFn: () => api<AiProfile[]>("ai/profiles") });
}

const assistKey = (r: ChatRef) => [...chatKeys.source(r.code, r.label), "assist", r.v ?? null] as const;

/** Senders of this chat that are also in other chats of the case, from numbers, accounts and names (no AI). */
export function useLocalMatches(r: ChatRef) {
  return useQuery({
    queryKey: [...chatKeys.source(r.code, r.label), "matches", r.v ?? null],
    queryFn: () => api<{ matches: SenderMatch[]; chats: number }>(`${base(r.code, r.label)}/matches${qs({ v: r.v })}`),
  });
}

/** Give a sender here and one in another chat the same name or party (or turn down an AI match). */
export function useApplyMatch(r: ChatRef) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      this: { name: string; phone: string };
      other_label: string;
      other: { name: string; phone: string };
      display_name?: string;
      party?: number | null;
      run_id?: string;
      accept?: boolean;
    }) => api(`${base(r.code, r.label)}/matches/apply${qs({ v: r.v })}`, { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => {
      // Names show in every chat and in the side-by-side timeline.
      client.invalidateQueries({ queryKey: chatKeys.all(r.code) });
    },
  });
}

/** The chat's recent runs, newest first. */
export function useAssistRuns(r: ChatRef) {
  return useQuery({
    queryKey: [...assistKey(r), "list"],
    queryFn: () => api<{ runs: AssistRun[] }>(`${base(r.code, r.label)}/assist${qs({ v: r.v })}`),
  });
}

/** One run; polls while the AI is working. */
export function useAssistRun(r: ChatRef, runId: string | undefined) {
  return useQuery({
    queryKey: [...assistKey(r), runId ?? null],
    queryFn: () => api<AssistRun>(`${base(r.code, r.label)}/assist/${runId}${qs({ v: r.v })}`),
    enabled: !!runId,
    refetchInterval: (q) => (q.state.data && ["queued", "running"].includes(q.state.data.status) ? 2000 : false),
  });
}

export function useStartAssist(r: ChatRef) {
  return useMutation({
    mutationFn: (body: {
      ai_profile?: number | null;
      kind?: AssistKind;
      model_id?: string;
      reasoning_effort?: string;
      fast_mode?: boolean;
    }) =>
      api<AssistRun>(`${base(r.code, r.label)}/assist${qs({ v: r.v })}`, { method: "POST", body: JSON.stringify(body) }),
  });
}

export function useDecideAssist(r: ChatRef, runId: string | undefined) {
  const client = useQueryClient();
  const changed = useProfilesChanged();
  return useMutation({
    mutationFn: async ({ accept, label }: { accept: boolean; label?: string }) => {
      const url = `${base(r.code, r.label)}/assist/${runId}/${accept ? "accept" : "reject"}${qs({ v: r.v })}`;
      return accept
        ? api<{ run: AssistRun; profile: ProfileDetail }>(url, { method: "POST", body: JSON.stringify({ label }) })
        : { run: await api<AssistRun>(url, { method: "POST" }), profile: undefined };
    },
    onSuccess: ({ run, profile }) => {
      client.setQueryData([...assistKey(r), run.run_id], run);
      client.invalidateQueries({ queryKey: [...assistKey(r), "list"] });
      if (profile) changed(profile);
    },
  });
}

// ------------------------------------------------------------------ the same conversation in several chats

const groupsUrl = (code: string) => `proceedings/${code}/chats/groups`;
const groupsKey = (code: string) => [...chatKeys.all(code), "groups"] as const;

/** Saved groups; with ``check`` also what the app finds now from file hashes, Teams ids and shared messages. */
export function useChatGroups(code: string, check = false) {
  return useQuery({
    queryKey: [...groupsKey(code), check ? "check" : "saved"],
    queryFn: () => api<ChatGroups>(`${groupsUrl(code)}${check ? "" : "?saved=1"}`),
    enabled: !!code,
  });
}

/** Name chats as one conversation, or (same: false) record that they are not. Only a label: no chat changes. */
export function useSaveGroup(code: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { labels: string[]; label?: string; note?: string; same?: boolean; origin?: ChatGroup["origin"]; run_id?: string }) =>
      api<ChatGroup>(groupsUrl(code), { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => client.invalidateQueries({ queryKey: groupsKey(code) }),
  });
}

export function useRemoveGroup(code: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api<void>(`${groupsUrl(code)}/${id}`, { method: "DELETE" }),
    onSuccess: () => client.invalidateQueries({ queryKey: groupsKey(code) }),
  });
}
