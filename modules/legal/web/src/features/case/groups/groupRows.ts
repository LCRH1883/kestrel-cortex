import type { PartyGroupRow } from "@caseorg/ui/parties/api";

/** Custom groups in tree order: each after the group it sits inside. */
export function treeOrder<T extends Pick<PartyGroupRow, "id" | "parent_id">>(custom: T[]): T[] {
  const ids = new Set(custom.map((g) => g.id));
  const out: T[] = [];
  const walk = (parent: number | null) => {
    for (const g of custom) {
      const p = g.parent_id !== null && ids.has(g.parent_id) ? g.parent_id : null;
      if (p === parent) {
        out.push(g);
        walk(g.id);
      }
    }
  };
  walk(null);
  return out;
}

/** The quiet line under a group's name: its defined term, and the group it sits inside. */
export function groupNotes(g: Pick<PartyGroupRow, "defined_term" | "parent_id">, nameOf: (id: number) => string | undefined): string {
  const parent = g.parent_id === null ? undefined : nameOf(g.parent_id);
  return [g.defined_term && `“${g.defined_term}”`, parent && `Inside ${parent}`].filter(Boolean).join(" · ");
}
