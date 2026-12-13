import { RELEVANCE } from "./evidenceList.ts";

/** Wording and undo for tagging or setting relevance on many items at once (pure; tested without a browser). */
export const relevanceLabel = (value: string) => RELEVANCE.find((r) => r.value === value)?.label ?? value;

/** The server's answer. ``scopes`` (removals) and ``before`` (relevance) are read in the same transaction as the change. */
export type Outcome = {
  changed: string[]; unchanged: string[]; missing: string[];
  scopes?: Record<string, ("everywhere" | "case")[]>; before?: Record<string, string>;
};
export type Change = { add_tag?: string; remove_tag?: string; relevance?: string; case_only?: boolean };

export function count(n: number) {
  return `${n} ${n === 1 ? "item" : "items"}`;
}

export function outcomeText(result: Outcome, change: Change) {
  const what = change.add_tag ? `tagged “${change.add_tag}”` : change.remove_tag ? `untagged “${change.remove_tag}”`
    : `marked ${relevanceLabel(change.relevance ?? "").toLowerCase()}`;
  const parts = [
    result.changed.length ? `${count(result.changed.length)} ${what}.` : "",
    result.unchanged.length ? `${count(result.unchanged.length)} already ${change.remove_tag ? "without it" : "had it"}.` : "",
    result.missing.length ? `Unavailable in this case — ${result.missing.length <= 3 ? result.missing.join(", ") : count(result.missing.length)}.` : "",
  ].filter(Boolean);
  return { level: result.missing.length ? "warning" : result.changed.length ? "success" : "info", text: parts.join(" ") } as const;
}

export type Step = { labels: string[]; change: Change };

/** The steps that put back what a change did: only the items it changed, each to its earlier state as the server
 * reported it. No steps when the server did not say (nothing is guessed). */
export function undoSteps(result: Outcome, change: Change): Step[] {
  const changed = result.changed;
  if (!changed.length) return [];
  if (change.add_tag) return [{ labels: changed, change: { remove_tag: change.add_tag } }];
  if (change.remove_tag) {
    const scopes = result.scopes;
    if (!scopes || changed.some((label) => !scopes[label]?.length)) return [];
    const where = (scope: "everywhere" | "case") => changed.filter((label) => scopes[label].includes(scope));
    return [
      { labels: where("everywhere"), change: { add_tag: change.remove_tag } },
      { labels: where("case"), change: { add_tag: change.remove_tag, case_only: true } },
    ].filter((step) => step.labels.length);
  }
  const before = result.before;
  if (!before || changed.some((label) => !before[label])) return [];
  const earlier = new Map<string, string[]>();
  for (const label of changed) earlier.set(before[label], [...(earlier.get(before[label]) ?? []), label]);
  return [...earlier].map(([relevance, labels]) => ({ labels, change: { relevance } }));
}
