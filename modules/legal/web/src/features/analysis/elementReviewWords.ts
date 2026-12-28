// A legal element's review state in words. Elements added from a claim template arrive "proposed": a checklist
// to review, not settled law. Accepting one marks it reviewed through the element's own PATCH (revision checked).
// No React here, so node --test can check the rules (elementReviewWords.test.ts).

const WORDS: Record<string, string> = { proposed: "Proposed", reviewed: "Reviewed", rejected: "Rejected" };

export const isProposed = (status?: string | null) => status === "proposed";

/** "Proposed", "Reviewed" or "Rejected"; null when the element has no state. */
export const elementReviewWord = (status?: string | null) => (status ? (WORDS[status] ?? status) : null);

/** The PATCH body that accepts an element: reviewed, at the revision the user saw. */
export const acceptBody = (element: { revision: number }) => ({ revision: element.revision, review_status: "reviewed" as const });

/** Elements in tree order (each parent followed by its children), with their depth for indenting. */
export function elementTree<T extends { id: number; parent_id: number | null; order: number }>(rows: T[]): { row: T; depth: number }[] {
  const out: { row: T; depth: number }[] = [];
  const ids = new Set(rows.map((r) => r.id));
  const byOrder = (a: T, b: T) => a.order - b.order || a.id - b.id;
  const walk = (parent: number | null, depth: number) => {
    for (const row of rows.filter((r) => (parent === null ? r.parent_id === null || !ids.has(r.parent_id) : r.parent_id === parent)).sort(byOrder)) {
      out.push({ row, depth });
      walk(row.id, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}
