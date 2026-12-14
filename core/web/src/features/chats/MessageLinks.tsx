import { useMemo } from "react";
import { useQuery, useQueries } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import { targetHref, targetTitle } from "@caseorg/viewers/pdf/types";
import { evidenceLink, personLink, RecordLinks, type Destination } from "../links/RecordLinks";
import type { NoteChat, ChatNotes } from "./notes/api";
import type { Appearance } from "./PeopleColours";

export type Filed = { label: string; title: string; ranges: [number, number][] };
export type MessageIndex = Map<number, Destination[]>;

function add(index: MessageIndex, from: number, to: number, link: Destination) {
  for (let i = from; i <= to; i++) {
    if (!index.has(i)) index.set(i, []);
    index.get(i)!.push(link);
  }
}

export function reviewIndex(code: string, filed: Filed[] = []) {
  const index: MessageIndex = new Map();
  for (const e of filed) {
    const link = evidenceLink(code, e.label, e.title);
    for (const [a, b] of e.ranges) add(index, a, b, link);
  }
  return index;
}

function coverage(chat: NoteChat | null) {
  return {
    queryKey: ["evidence", chat?.code, chat?.label, "message-links", chat?.version, chat?.generation],
    enabled: !!chat?.generation,
    queryFn: () => api<Filed[]>(`proceedings/${chat!.code}/record-links?` + new URLSearchParams({
      source: `chat:${chat!.label}`, version: String(chat!.version), generation: String(chat!.generation),
    })),
    retry: false, gcTime: 0,
  };
}

export function useMessageLinks(chat: NoteChat | null, notes: ChatNotes) {
  const { data } = useQuery(coverage(chat));
  return useMemo(() => chat ? messageIndex(chat, notes, data) : new Map<number, Destination[]>(), [chat, notes, data]);
}

export function useColumnLinks(chats: NoteChat[], notes: ChatNotes[]) {
  const results = useQueries({ queries: chats.map(coverage) });
  const stamp = results.map(r => r.dataUpdatedAt).join(",");
  return useMemo(() => chats.map((c, i) => messageIndex(c, notes[i], results[i].data)), [chats, notes, stamp]);
}

function messageIndex(chat: NoteChat, notes: ChatNotes, data?: Filed[]) {
  const { code } = chat;
  const index = reviewIndex(code, data);
  const anchors = new Map(notes.annotations.map(a => [a.anchor_id, a]));
  for (const a of notes.annotations) {
    for (const event of a.events) add(index, a.from_seq, a.to_seq, {
      group: "Timeline", title: event.description, reference: event.date_label, url: chronologyEventUrl(code, event.id),
    });
  }
  for (const u of notes.uses) {
    const a = anchors.get(u.anchor_id);
    if (a) add(index, a.from_seq, a.to_seq, {
      group: u.claim ? "Claims" : "Propositions", url: targetHref(code, u),
      title: targetTitle(u) || u.explanation || "Evidence use", reference: u.target,
    });
  }
  return index;
}

export function MessageLinks({ code, seq, style, links = [] }: {
  code: string; seq: number; style?: Appearance; links?: Destination[];
}) {
  const person = style?.partyId && style.person ? personLink(code, style.partyId, style.person) : null;
  if (!links.length && !person) return null;
  const labels = links.flatMap(l => l.group === "Evidence" && l.reference ? [l.reference] : []);
  return <RecordLinks code={code} name={`Linked records for message ${seq}`}
    links={person ? [...links, person] : links} labels={labels} badge={labels.length ? "In evidence" : undefined} />;
}
