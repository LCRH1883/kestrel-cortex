// Pure helpers for the Purview export import (no React, no network), so they can be tested with Node.
import type { PurviewFile, PurviewResponse } from "./types";

/** Add the next page of an export to what has been stored so far. Export facts and gaps come from the newest page. */
export function mergePurviewPages(prev: PurviewResponse | null, next: PurviewResponse): PurviewResponse {
  if (!prev) return next;
  return {
    ...next,
    offset: prev.offset,
    chats: [...prev.chats, ...next.chats],
    kept: [...prev.kept, ...next.kept],
    failed: [...prev.failed, ...next.failed],
  };
}

/** HTML files dealt with so far (stored, already stored or failed). */
export function purviewDone(r: PurviewResponse): number {
  return r.chats.length + r.kept.length + r.failed.length;
}

export interface PurviewGroup {
  /** ThreadId when the item report gives one, else the conversation name, else the file itself. */
  key: string;
  name: string;
  files: PurviewFile[];
}

/** Transcript files grouped into conversations, in the order first seen. One chat can span several files. */
export function groupByConversation(chats: PurviewFile[]): PurviewGroup[] {
  const groups = new Map<string, PurviewGroup>();
  for (const c of chats) {
    const key = c.thread_id ? `t:${c.thread_id}` : c.conversation_name ? `n:${c.conversation_name}` : `f:${c.file}`;
    const group = groups.get(key) ?? { key, name: c.conversation_name || c.title || c.name, files: [] };
    group.files.push(c);
    groups.set(key, group);
  }
  return [...groups.values()];
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}
