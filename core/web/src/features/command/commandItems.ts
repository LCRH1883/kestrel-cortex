/**
 * What the ⌘K box offers for a query: places to go to, cases to switch to and actions. Pure matching, so it can
 * be tested without a browser; search results come from the search API and are shown alongside.
 */

/** Something the box can open: a screen or a case. */
export interface Target {
  key: string;
  label: string;
  /** Second line, e.g. a place's hint. */
  detail?: string;
  to: string;
  /** Extra words it answers to, besides its label. */
  words?: string;
}

/** Something the box can do. `needsCase` actions are left out when no case is open. */
export interface Action {
  key: string;
  label: string;
  words: string;
  needsCase?: boolean;
}

/** The parts of a sidebar place the box needs (structurally the same as navPlaces' NavPlace). */
interface PlaceLike {
  key: string;
  label: string;
  hint: string;
  subs: { label: string; to: (code: string) => string; needsCase?: boolean }[];
}

const words = (text: string) => text.toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean);

/**
 * How well `query` names `label` (plus `extra` words): 0 = not at all. Every query word must start a word of
 * the label or extras. Ranked: a part of the label ("Law → Legislation" has two) equal to the query, then a part
 * starting with it, then all words found in the label, then words found only in the extras.
 */
export function matchScore(query: string, label: string, extra = ""): number {
  const q = query.trim().toLowerCase();
  if (!q) return 0;
  const found = (hay: string[]) => words(q).every((w) => hay.some((h) => h.startsWith(w)));
  if (!found(words(`${label} ${extra}`))) return 0;
  const parts = label.toLowerCase().split(" → ");
  if (parts.some((p) => p === q)) return 4;
  if (parts.some((p) => p.startsWith(q))) return 3;
  return found(words(label)) ? 2 : 1;
}

function best<T>(items: T[], score: (t: T) => number, limit: number): T[] {
  return items
    .map((item, order) => ({ item, order, s: score(item) }))
    .filter((x) => x.s > 0)
    .sort((a, b) => b.s - a.s || a.order - b.order)
    .slice(0, limit)
    .map((x) => x.item);
}

/** Every screen in the sidebar as a target: "Law → Legislation", or just "Chronology" for single-screen places. */
export function navTargets(places: PlaceLike[], code: string | undefined): Target[] {
  return places.flatMap((place) =>
    place.subs
      .filter((sub) => !sub.needsCase || code)
      .map((sub) => ({
        key: `nav:${place.key}:${sub.label}`,
        label: place.subs.length > 1 ? `${place.label} → ${sub.label}` : place.label,
        detail: place.hint,
        to: sub.to(code ?? ""),
        words: `${sub.label} ${place.hint}`,
      })),
  );
}

/** Places and cases that match, best first. Nothing for an empty query. */
export function goTo(query: string, targets: Target[], limit = 5): Target[] {
  return best(targets, (t) => matchScore(query, t.label, t.words), limit);
}

/** The actions that match; with an empty query, all of them (so the box shows what it can do). */
export function matchActions(query: string, actions: Action[], inCase: boolean): Action[] {
  const usable = actions.filter((a) => inCase || !a.needsCase);
  if (!query.trim()) return usable;
  return best(usable, (a) => matchScore(query, a.label, a.words), usable.length);
}

const KIND: Record<string, string> = {
  evidence_passage: "Evidence",
  evidence_item: "Evidence",
  binder_location: "Binder",
  claim: "Claim",
  pleading_paragraph: "Court document",
  draft: "Draft",
  proceeding: "Case",
  authority: "Case law",
  argument: "Argument",
  proposition: "Proposition",
  incident: "Incident",
  inference: "Reasoning",
  chronology: "Event",
  event: "Event",
  case_document: "Court document",
  application: "Application",
  legislation: "Legislation",
  correspondence: "Correspondence",
  chat_transcript: "Chat",
  task: "Task",
  person: "Person",
};

/** One word for a search result's kind, for the box's narrow rows. A letter's text is found like evidence but is not. */
export function kindWord(kind: string, area?: string): string {
  if (area === "correspondence") return KIND.correspondence;
  return KIND[kind] ?? kind.replace(/_/g, " ").replace(/^./, (ch) => ch.toUpperCase());
}

/** The full search page for `q`, keeping the page's other settings when already there. */
export function searchHref(code: string, q: string, currentSearch: string | null): string {
  const params = new URLSearchParams(currentSearch ?? "");
  params.set("q", q.trim());
  params.delete("page");
  return `/c/${encodeURIComponent(code)}/search?${params.toString()}`;
}

/** The first `limit` results, one per item: a passage and its whole item (same label) show once. */
export function topResults<T extends { label?: string | null; url: string }>(results: T[], limit: number): T[] {
  const seen = new Set<string>();
  const out: T[] = [];
  for (const r of results) {
    const key = r.label || r.url;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(r);
    if (out.length === limit) break;
  }
  return out;
}
