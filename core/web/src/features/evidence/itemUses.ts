import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";

/** One record that uses the file, however many passages of it the record cites. */
export interface UseLink {
  kind: string;
  reference: string;
  title: string;
  url: string;
  /** A short line, e.g. "Volume 2, tab 7". */
  detail: string;
  /** The record cannot change. */
  locked: boolean;
}

export interface UseGroup {
  group: string;
  heading: string;
  links: UseLink[];
}

export interface ItemUses {
  groups: UseGroup[];
  total: number;
  /** Something could not be checked: the list must not be read as whole. */
  incomplete: boolean;
}

/** Every place in this case that uses the item. Shares the "uses" key, so linking a passage refreshes it. */
export function useItemUses(code: string, label: string, enabled = true) {
  return useQuery({
    queryKey: ["uses", code, label, "overview"],
    queryFn: () => api<ItemUses>(`proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label)}/overview?v=2`),
    enabled,
    // Other screens can create records or withdraw access without changing this item's details.
    staleTime: 0,
    gcTime: 0,
    refetchOnWindowFocus: true,
  });
}

/** "used in 7 places". Nothing while it is unknown, not whole, or none: a wrong number is worse than no number. */
export function usedIn(uses: ItemUses | undefined): string | undefined {
  if (!uses || uses.incomplete || !uses.total) return undefined;
  return `used in ${uses.total} ${uses.total === 1 ? "place" : "places"}`;
}

/** The line above the list in "Move to Trash?". No number when the list is not whole. */
export function usedInCase(uses: ItemUses): string | undefined {
  const words = usedIn(uses);
  const locked = uses.groups.flatMap((group) => group.links).filter((link) => link.locked).length;
  if (words) return `${words[0].toUpperCase()}${words.slice(1)} in this case${locked ? `, ${locked} locked` : ""}`;
  return uses.total ? "Used in this case" : undefined;
}

/** The claims and facts that no listed passage already opens: those still need a row of their own. */
export function withoutPassage(links: UseLink[], opened: string[]): UseLink[] {
  const seen = new Set(opened);
  return links.filter((link) => !seen.has(link.url));
}

export const PREVIEW = 3;

/** The first rows of a group, and the rest behind "Show all". */
export function preview<T>(rows: T[]): { first: T[]; rest: T[] } {
  return { first: rows.slice(0, PREVIEW), rest: rows.slice(PREVIEW) };
}
