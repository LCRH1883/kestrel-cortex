/** Pure helpers for the Case correspondence list: view tabs, the filter bar's fields and pills. No React here. */
import type { FacetField, FacetValue } from "@caseorg/ui/lists/listBar";
import { formatDate } from "@caseorg/ui/time/zoneTime.ts";

export interface CorrFilters {
  q: string;
  from: string;
  to: string;
  after: string;
  before: string;
  has_attachment: boolean;
  privilege: string;
  type: string;
  /** "sent": mail you sent; "received": everything else. */
  direction: string;
  /** The value of the app's own filter field (CorrespondenceExtension.markFilter), never sent to the server. */
  mark: string;
}

export const EMPTY_FILTERS: CorrFilters = {
  q: "", from: "", to: "", after: "", before: "", has_attachment: false, privilege: "", type: "", direction: "", mark: "",
};

/** Messages and independently written records share this query. App-specific marks are applied separately. */
export function filterParams(filters: CorrFilters): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (key === "mark") continue;
    if (value === true) params.set(key, "1");
    else if (typeof value === "string" && value.trim()) params.set(key, value.trim());
  }
  return params.toString();
}

/** The tabs, in order. Each tab other than All shows one section of sections.ts. */
export const CORR_VIEWS = [
  { key: "all", label: "All", section: "" },
  { key: "letters", label: "Letters", section: "Letters" },
  { key: "email", label: "Email", section: "Email" },
  { key: "other", label: "Other", section: "Other correspondence" },
] as const;

export type CorrView = (typeof CORR_VIEWS)[number]["key"];

export function corrView(value: unknown): CorrView {
  return CORR_VIEWS.find((v) => v.key === value)?.key ?? "all";
}

/** Section titles a tab hides (the `hidden` argument of correspondenceSections and newestVisibleMessage). */
export function hiddenForView(view: CorrView): string[] {
  const keep = CORR_VIEWS.find((v) => v.key === view)?.section;
  return keep ? CORR_VIEWS.filter((v) => v.section && v.section !== keep).map((v) => v.section) : [];
}

/** Tab counts from the loaded count of each section; All is their sum. */
export function viewCounts(sectionCounts: Record<string, number>): Record<CorrView, number> {
  const out = { all: 0, letters: 0, email: 0, other: 0 } as Record<CorrView, number>;
  for (const v of CORR_VIEWS) {
    if (!v.section) continue;
    out[v.key] = sectionCounts[v.section] ?? 0;
    out.all += out[v.key];
  }
  return out;
}

/** The "+ Filter" fields. Keys are the filter (and query) keys; each is single-select. */
export const FILTER_FIELDS: FacetField[] = [
  { key: "type", label: "Type", section: "Kind", multiple: false, options: [
    { value: "email", label: "Email" }, { value: "letter", label: "Letter" }, { value: "chat", label: "Chat message" },
    { value: "fax", label: "Fax" }, { value: "other", label: "Other" },
  ] },
  { key: "direction", label: "Sent or received", section: "Kind", multiple: false, options: [
    { value: "received", label: "Received" }, { value: "sent", label: "Sent by you" },
  ] },
  { key: "has_attachment", label: "Attachments", section: "Attachments", multiple: false, options: [
    { value: "1", label: "Has attachment" },
  ] },
  { key: "privilege", label: "Privilege", section: "Privilege", multiple: false, options: [
    { value: "claimed", label: "Privileged, not for court" }, { value: "possible", label: "Possible privilege" },
    { value: "disputed", label: "Disputed privilege" }, { value: "none", label: "For court (untagged)" },
  ] },
];

export function facetValue(f: CorrFilters): FacetValue {
  return {
    type: f.type ? [f.type] : [],
    direction: f.direction ? [f.direction] : [],
    has_attachment: f.has_attachment ? ["1"] : [],
    privilege: f.privilege ? [f.privilege] : [],
    mark: f.mark ? [f.mark] : [],
  };
}

/** Apply one changed field from the filter bar. */
export function withFacet(f: CorrFilters, key: string, values: string[] | undefined): CorrFilters {
  const v = values?.[0] ?? "";
  if (key === "has_attachment") return { ...f, has_attachment: v === "1" };
  if (key === "type" || key === "direction" || key === "privilege" || key === "mark") return { ...f, [key]: v };
  return f;
}

/** Pills for the text filters that have no field in "+ Filter" (set by search operators or an older version). */
export function textPills(f: CorrFilters): { key: keyof CorrFilters; text: string }[] {
  const pills: { key: keyof CorrFilters; text: string }[] = [];
  if (f.from.trim()) pills.push({ key: "from", text: `From: ${f.from.trim()}` });
  if (f.to.trim()) pills.push({ key: "to", text: `To, Cc or Bcc: ${f.to.trim()}` });
  if (f.after.trim()) pills.push({ key: "after", text: `Sent on or after ${formatDate(f.after.trim(), f.after.trim())}` });
  if (f.before.trim()) pills.push({ key: "before", text: `Sent on or before ${formatDate(f.before.trim(), f.before.trim())}` });
  return pills;
}

/** "12 messages", or "200 of 450 messages loaded" while more pages wait. */
export function loadedText(loaded: number, total: number | undefined): string {
  if (total === undefined) return "";
  const noun = total === 1 ? "message" : "messages";
  return loaded < total ? `${loaded} of ${total} ${noun} loaded` : `${total} ${noun}`;
}

const EMPTY_NAMES: Record<CorrView, string> = {
  all: "correspondence", letters: "letters", email: "email", other: "other correspondence",
};

/** The line in an empty list: what is still loading, what filters hide, or that there is none yet. */
export function emptyListText(view: CorrView, { more, filtered }: { more: boolean; filtered: boolean }): string {
  if (more) return "None loaded yet.";
  if (filtered) return "No matches.";
  return `No ${EMPTY_NAMES[view]} yet.`;
}
