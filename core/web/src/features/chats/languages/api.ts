import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import { chatKeys, type ChatRef } from "../api";
import type { ChatLanguages } from "./words";

const base = (r: ChatRef) => `proceedings/${r.code}/chats/${encodeURIComponent(r.label)}`;
const query = (r: ChatRef, extra: Record<string, string | number | undefined> = {}) => {
  const p = new URLSearchParams();
  for (const [k, val] of Object.entries({ v: r.v, gen: r.gen, ...extra })) if (val != null) p.set(k, String(val));
  const s = p.toString();
  return s ? `?${s}` : "";
};
const key = (r: ChatRef) => [...chatKeys.source(r.code, r.label), "languages", r.v ?? null, r.gen ?? null] as const;

/** How many messages of the chat are in each language. Polls while messages are still being looked at. */
export function useChatLanguages(r: ChatRef, enabled = true) {
  return useQuery({
    queryKey: key(r),
    queryFn: () => api<ChatLanguages>(`${base(r)}/languages${query(r)}`),
    enabled: enabled && !!r.label,
    refetchInterval: (q) => (q.state.data?.available && q.state.data.pending > 0 ? 5000 : false),
  });
}

/** Queue the detection for this chat on this computer. It only does what is missing. */
export function useDetectLanguages(r: ChatRef) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => api<ChatLanguages>(`${base(r)}/languages${query(r)}`, { method: "POST", body: "{}" }),
    onSuccess: () => client.invalidateQueries({ queryKey: chatKeys.source(r.code, r.label) }),
  });
}

/** A voice note whose transcript contains the words searched for. `seq` is the message that sent it, when linked. */
export interface TranscriptHit {
  transcript: number;
  media: number;
  name: string;
  seq: number | null;
  snippet: string;
  status: string;
  status_label: string;
  model: string;
}

/** Words in the transcripts of the chat's voice notes (rejected transcripts are not searched). */
export function useTranscriptHits(r: ChatRef, q: string) {
  return useQuery({
    queryKey: [...chatKeys.source(r.code, r.label), "transcript-search", r.v ?? null, r.gen ?? null, q],
    queryFn: () => api<{ hits: TranscriptHit[]; total: number }>(`${base(r)}/transcripts/search${query(r, { q })}`),
    enabled: !!r.label && q.trim().length >= 2,
  });
}
