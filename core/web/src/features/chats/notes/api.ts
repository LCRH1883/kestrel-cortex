import { loadAnnotations } from "./loadAnnotations";
import { useMutation, useQueries, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { api } from "@caseorg/api-client/api";
import type { CommentCategory } from "@caseorg/viewers/pdf/PdfReader";
import { sourceUses, type Anchor, type EvidenceUse } from "@caseorg/viewers/pdf/types";

/** Which chat (and parse) notes and evidence belong to. */
export interface NoteChat {
  code: string;
  label: string;
  version: number;
  generation?: number | null;
}

/** An inclusive run of messages in one chat, by seq. */
export interface SeqRange {
  from: number;
  to: number;
}

export interface ChatNoteComment {
  id: number;
  category: CommentCategory;
  category_label?: string;
  body: string;
  resolved: boolean;
  created_by: string | null;
  created_at: string;
}

export interface ChatAnnotation {
  anchor_id: number;
  from_seq: number;
  to_seq: number;
  quote: string;
  comments: ChatNoteComment[];
  /** Tags on these messages in this case. */
  tags: ChatPassageTag[];
  /** Chronology events in this case with an account citing these messages. */
  events: { id: number; description: string; date_label: string }[];
}

export type ChatAnchor = Anchor & { from_seq: number; to_seq: number };

export interface ChatPassageTag {
  id: number;
  tag_id: number;
  name: string;
  color: string;
}

const enc = encodeURIComponent;

function qs(params: Record<string, string | number | null | undefined>) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v != null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

/** The anchor for a message or a run of messages (the server returns an identical one if it exists). */
export function anchorRange(c: NoteChat, r: SeqRange) {
  return api<ChatAnchor>(`proceedings/${c.code}/chats/${enc(c.label)}/anchor${qs({ v: c.version })}`, {
    method: "POST",
    body: JSON.stringify({ from_seq: r.from, to_seq: r.to, ...(c.generation != null ? { gen: c.generation } : {}) }),
  });
}

/** Query keys share the reader's prefixes, so the reader's invalidations refresh these too. */
export const noteKeys = {
  uses: (c: NoteChat) => ["uses", c.code, c.label, c.version] as const,
  annotations: (c: NoteChat) => ["comments", c.code, c.label, c.version, "chat", c.generation ?? null] as const,
};

export interface ChatNotes {
  annotations: ChatAnnotation[];
  uses: EvidenceUse[];
  /** Per message seq: how many notes and evidence uses cover it. */
  index: Map<number, SeqMarks>;
  error: Error | null;
}

const EMPTY: ChatNotes = { annotations: [], uses: [], index: new Map(), error: null };

/** Notes and evidence uses of several chats (one per timeline column), in the same order. */
export function useManyChatNotes(chats: NoteChat[]): ChatNotes[] {
  const uses = useQueries({
    // A column with no reading (a private import side by side) has no notes or uses to load.
    queries: chats.map((c) => ({ queryKey: noteKeys.uses(c), queryFn: () => sourceUses(c.code, c.label, c.version),
      enabled: c.generation != null })),
  });
  const ids = uses.map((u) => [...new Set((u.data ?? []).map((x) => x.anchor_id))].sort((a, b) => a - b).join(","));
  const anns = useQueries({
    queries: chats.map((c, i) => ({
      queryKey: [...noteKeys.annotations(c), ids[i]],
      queryFn: () => loadAnnotations(ids[i], anchors =>
        api<ChatAnnotation[]>(
          `proceedings/${c.code}/chats/${enc(c.label)}/annotations${qs({ v: c.version, gen: c.generation, anchors })}`,
        ),
      ),
      enabled: c.generation != null && !uses[i].isPending,
    })),
  });
  const stamp = [...uses, ...anns].map((q) => q.dataUpdatedAt).join(",");
  // eslint-disable-next-line react-hooks/exhaustive-deps -- recomputed when any query's data changes
  return useMemo(
    () =>
      chats.map((_, i) => {
        const a = anns[i]?.data ?? [];
        const u = uses[i]?.data ?? [];
        return { annotations: a, uses: u, index: buildIndex(a, u), error: anns[i]?.error ?? uses[i]?.error ?? null };
      }),
    [stamp, chats.length],
  );
}

/** Notes and evidence uses of one chat. */
export function useChatNotes(c: NoteChat | null): ChatNotes {
  const list = useMemo(() => (c ? [c] : []), [c]);
  return useManyChatNotes(list)[0] ?? EMPTY;
}

export interface SeqMarks {
  notes: number;
  uses: number;
  events: number;
  /** Names of the tags on passages covering the message. */
  tags: string[];
  /** Ids of the "not for court" marks on the message (marks/marks.ts adds them). */
  court?: number[];
}

/** Per seq: notes (comments on anchors covering it), evidence uses and events (on anchors covering it). */
export function buildIndex(annotations: ChatAnnotation[], uses: EvidenceUse[]) {
  const out = new Map<number, SeqMarks>();
  const byAnchor = new Map(annotations.map((a) => [a.anchor_id, a]));
  const add = (a: ChatAnnotation, key: "notes" | "uses" | "events", n: number) => {
    for (let s = a.from_seq; s <= a.to_seq; s++) {
      const m = out.get(s) ?? { notes: 0, uses: 0, events: 0, tags: [] };
      m[key] += n;
      out.set(s, m);
    }
  };
  for (const a of annotations) {
    if (a.comments.length) add(a, "notes", a.comments.length);
    if (a.events?.length) add(a, "events", a.events.length);
    for (const t of a.tags ?? [])
      for (let s = a.from_seq; s <= a.to_seq; s++) {
        const m = out.get(s) ?? { notes: 0, uses: 0, events: 0, tags: [] };
        if (!m.tags.includes(t.name)) m.tags.push(t.name);
        out.set(s, m);
      }
  }
  for (const u of uses) {
    const a = byAnchor.get(u.anchor_id);
    if (a) add(a, "uses", 1);
  }
  return out;
}

/** Create a note: anchor the range, then add the comment to it. */
export function useAddNote(c: NoteChat) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ range, body, category }: { range: SeqRange; body: string; category: CommentCategory }) => {
      const a = await anchorRange(c, range);
      return api<ChatNoteComment>(`proceedings/${c.code}/evidence/${enc(c.label)}/versions/${c.version}/comments`, {
        method: "POST",
        body: JSON.stringify({ anchor_id: a.id, body, category }),
      });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["comments", c.code, c.label, c.version] }),
  });
}

/** Edit, resolve or delete a note (the same endpoints the reader's comment list uses). */
export function useNoteActions(c: NoteChat) {
  const qc = useQueryClient();
  const invalidate = () => qc.invalidateQueries({ queryKey: ["comments", c.code, c.label, c.version] });
  const patch = useMutation({
    mutationFn: ({ id, ...body }: { id: number; body?: string; category?: CommentCategory; resolved?: boolean }) =>
      api(`proceedings/${c.code}/comments/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: invalidate,
  });
  const remove = useMutation({
    mutationFn: (id: number) => api(`proceedings/${c.code}/comments/${id}`, { method: "DELETE" }),
    onSuccess: invalidate,
  });
  return { patch, remove };
}

/** Tag messages: anchor the range, then add each tag (an existing one by id, or a new one by name). */
export function useAddTags(c: NoteChat) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ range, tags }: { range: SeqRange; tags: (number | string)[] }) => {
      const a = await anchorRange(c, range);
      for (const t of tags)
        await api<ChatPassageTag>(`proceedings/${c.code}/anchors/${a.id}/tags`, {
          method: "POST",
          body: JSON.stringify(typeof t === "number" ? { tag: t } : { name: t }),
        });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["comments", c.code, c.label, c.version] });
      qc.invalidateQueries({ queryKey: ["tags"] });
    },
  });
}

/** Remove a tag from a passage (this case only). */
export function useRemoveTag(c: NoteChat) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api(`proceedings/${c.code}/anchor-tags/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["comments", c.code, c.label, c.version] }),
  });
}
