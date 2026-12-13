import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { api, apiUrl } from "@caseorg/api-client/api";
import { chatKeys, type ChatRef } from "../api";
import { refreshChatEvidence } from "../cache";
import { groupBySeq, type ChatMedia, type ChatMediaIndex, type MessageMediaMap } from "./words";

const base = (r: ChatRef) => `proceedings/${r.code}/chats/${encodeURIComponent(r.label)}/media`;
const query = (r: ChatRef, gen = true) => {
  const p = new URLSearchParams();
  if (r.v != null) p.set("v", String(r.v));
  if (gen && r.gen != null) p.set("gen", String(r.gen));
  const s = p.toString();
  return s ? `?${s}` : "";
};
const key = (r: ChatRef) => [...chatKeys.source(r.code, r.label), "media", r.v ?? null, r.gen ?? null] as const;

/** The file itself (photos, sound and video play in the page; add `download` to save it). */
export const mediaFileUrl = (r: ChatRef, id: number, download = false) =>
  apiUrl(`${base(r)}/${id}/file${query(r, false)}${download ? `${r.v != null ? "&" : "?"}download=1` : ""}`);
/** A small JPEG of a photo. Derived from the photo on request; never evidence. */
export const mediaPreviewUrl = (r: ChatRef, id: number) => apiUrl(`${base(r)}/${id}/preview${query(r, false)}`);

const BUSY = new Set(["pending", "running"]);

/** A chat's files with the messages that sent them. Polls while the files are still being listed. */
export function useChatMedia(r: ChatRef, enabled = true, generation?: number | null) {
  const media = useQuery({
    // The reading shown is part of the key: after a re-read the links are fetched for the new message numbers.
    queryKey: [...key(r), generation ?? null],
    queryFn: () => api<ChatMedia>(`${base(r)}${query(r)}`),
    enabled: enabled && !!r.label,
    refetchInterval: (q) => (BUSY.has(q.state.data?.index.status ?? "") ? 3000 : false),
  });
  const bySeq: MessageMediaMap = useMemo(() => groupBySeq(media.data), [media.data]);
  return { ...media, bySeq };
}

function useChange<Body, Out>(r: ChatRef, path: (body: Body) => string, send: (body: Body) => unknown) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Body) =>
      api<Out>(`${base(r)}${path(body)}${query(r)}`, { method: "POST", body: JSON.stringify(send(body) ?? {}) }),
    onSuccess: () => refreshChatEvidence(client, r.label),
  });
}

export interface AddResult {
  id: number;
  name: string;
  status: "added" | "already_added" | "error";
  detail?: string;
}

/** Make files evidence items of their own (linked back to the chat). Doing it twice adds nothing. */
export const useAddAsEvidence = (r: ChatRef) =>
  useChange<number[], ChatMedia & { results: AddResult[] }>(r, () => "/add", (ids) => ({ ids }));

/** Confirm or reject a link that was only suggested from the app's file numbering. */
export const useDecideLink = (r: ChatRef) =>
  useChange<{ id: number; decision: "confirmed" | "rejected" }, { id: number; status: string }>(
    r,
    (b) => `/links/${b.id}`,
    (b) => ({ decision: b.decision }),
  );

/** List the export's files (again): for chats read before files were listed, or after a refusal was fixed. */
export const useListMedia = (r: ChatRef) => useChange<void, ChatMediaIndex>(r, () => "/index", () => ({}));
