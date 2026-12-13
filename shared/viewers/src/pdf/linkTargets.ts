import type { Anchor, EvidenceUse } from "./types";

export type LinkTarget = `claim:${string}` | `prop:${string}`;

type Passage = Pick<Anchor, "id" | "kind" | "segments" | "description" | "version" | "label">;
type Use = Pick<EvidenceUse, "anchor_id" | "anchor_kind" | "segments" | "quote" | "version" | "label">;

/** One passage can be selected under several IDs. Group by exact location, never quoted words alone. */
function passageKey(kind: Anchor["kind"], label: string, version: number, segments: Anchor["segments"], description: string, id: number) {
  if (kind === "text" && segments.length && segments.every((s) => s.block_id != null && s.start != null && s.end != null)) {
    return JSON.stringify([kind, label, version, segments.map((s) => [s.block_id, s.start, s.end])]);
  }
  if (kind === "region" && segments.length && segments.every((s) => s.rects.length)) {
    return JSON.stringify([kind, label, version, description, segments.map((s) => [s.page, s.rects])]);
  }
  return JSON.stringify([kind, label, version, id]);
}

function useKey(use: Use) {
  return passageKey(use.anchor_kind, use.label, use.version, use.segments, use.quote, use.anchor_id);
}

export function samePassage(anchor: Passage, use: Use) {
  if (anchor.label !== use.label || anchor.version !== use.version || anchor.kind !== use.anchor_kind) return false;
  return anchor.id === use.anchor_id ||
    passageKey(anchor.kind, anchor.label, anchor.version, anchor.segments, anchor.description, anchor.id) === useKey(use);
}

export function byPassage<T extends Use>(uses: T[]) {
  const groups = new Map<string, T[]>();
  for (const use of uses) {
    const key = useKey(use);
    const group = groups.get(key);
    if (group) group.push(use);
    else groups.set(key, [use]);
  }
  return [...groups.values()];
}

/** The same passage may be linked to several targets, but only once to each one. */
export function passageTargets(
  uses: (Use & Pick<EvidenceUse, "claim" | "proposition">)[],
  anchor: Passage | null,
  choice?: LinkTarget,
) {
  const linked = new Set<LinkTarget>();
  for (const use of uses) {
    if (!anchor || !samePassage(anchor, use)) continue;
    if (use.claim) linked.add(`claim:${use.claim}`);
    if (use.proposition) linked.add(`prop:${use.proposition.local_id}`);
  }
  return { linked, selected: anchor && choice && !linked.has(choice) ? choice : undefined };
}
