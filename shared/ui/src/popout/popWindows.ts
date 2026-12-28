import type { PopItem } from "./popOut.ts";

/** Which floating windows are open. Pure; tested without a browser. */
export interface OpenPop { item: PopItem; small: boolean; /** Higher is nearer the front. */ at: number }
/** At most this many stand open; opening another shrinks the one used longest ago. */
export const MOST_OPEN = 3;

export const popKey = (i: PopItem) => [i.kind, i.code, i.id].map(encodeURIComponent).join("/");
const nextAt = (list: readonly OpenPop[]) => list.reduce((max, p) => Math.max(max, p.at), 0) + 1;

/** Open an item, or bring its window to the front when it is open already. */
export function openPop(list: readonly OpenPop[], item: PopItem): OpenPop[] {
  const key = popKey(item), at = nextAt(list);
  const others = list.filter((p) => popKey(p.item) !== key);
  const standing = others.filter((p) => !p.small).sort((a, b) => a.at - b.at);
  const shrink = new Set(standing.slice(0, Math.max(0, standing.length - (MOST_OPEN - 1))).map((p) => popKey(p.item)));
  const next = { item, small: false, at };
  const place = list.findIndex((p) => popKey(p.item) === key);
  const kept = list.map((p, i) => (i === place ? next : shrink.has(popKey(p.item)) ? { ...p, small: true } : p));
  return place < 0 ? [...kept, next] : kept;
}

export function shrinkPop(list: readonly OpenPop[], item: PopItem): OpenPop[] {
  return list.map((p) => (popKey(p.item) === popKey(item) ? { ...p, small: true } : p));
}

export function closePop(list: readonly OpenPop[], item: PopItem): OpenPop[] {
  return list.filter((p) => popKey(p.item) !== popKey(item));
}

/** The address of an item's separate window. ``from`` names the main window it belongs to. */
export function popUrl(item: PopItem, from: string): string {
  return `/pop/${[item.code, item.kind, item.id].map(encodeURIComponent).join("/")}?from=${encodeURIComponent(from)}`;
}

/** Read back from an address; null when it is not one. */
export function popFromUrl(path: string, search: string): { item: PopItem; from: string } | null {
  const m = /^\/pop\/([^/]+)\/([^/]+)\/([^/]+)\/?$/.exec(path);
  if (!m) return null;
  try {
    const [code, kind, id] = m.slice(1).map(decodeURIComponent);
    return { item: { code, kind, id }, from: new URLSearchParams(search).get("from") ?? "" };
  } catch {
    return null;
  }
}

/** A stored list of items, with anything that is not one left out. */
export function readItems(raw: string | null): PopItem[] {
  try {
    const list: unknown = JSON.parse(raw ?? "[]");
    if (!Array.isArray(list)) return [];
    return list.filter((i): i is PopItem => !!i && ["kind", "code", "id"].every((k) => typeof (i as Record<string, unknown>)[k] === "string"));
  } catch {
    return [];
  }
}
