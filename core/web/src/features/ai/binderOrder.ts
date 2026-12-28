/** A "New order for a binder" suggestion as the Inbox shows it. Pure, so it can be tested with node --test. */

export interface BinderOrderRow {
  id: string;
  /** "EV-0042 Site photographs", "Cover or tab sheet", or that this reader may not see what it is. */
  name: string;
  volume: number;
  /** "Tab B", "Tab A (was Tab B)", or empty when it has none. */
  tab: string;
  /** "was 3rd", or empty when it keeps its place. */
  moved: string;
}

const ordinal = (n: number) => {
  const teen = n % 100 >= 11 && n % 100 <= 13;
  return `${n}${teen ? "th" : (["th", "st", "nd", "rd"][n % 10] ?? "th")}`;
};

const tabName = (tab: unknown) => (typeof tab === "string" && tab ? `Tab ${tab}` : "no tab");

export function binderOrderView(payload: Record<string, unknown> | null | undefined): {
  binder: string;
  edition: number | null;
  volumes: number;
  rows: BinderOrderRow[];
  /** Tab names change while cover sheets keep their wording. */
  checkCovers: boolean;
} {
  const raw = Array.isArray(payload?.sections) ? (payload.sections as Record<string, unknown>[]) : [];
  const rows = raw.map((s, i) => ({
    id: String(s.id),
    name: s.withheld
      ? "A document you cannot open here"
      : s.label
        ? [s.label, s.title].filter(Boolean).join(" ")
        : s.cover_sheet ? "Cover or tab sheet" : "Inserted sheet",
    volume: Number(s.volume),
    tab: s.tab === s.was_tab ? (s.tab ? tabName(s.tab) : "") : `${tabName(s.tab)} (was ${tabName(s.was_tab)})`,
    moved: s.was_position === i + 1 ? "" : `was ${ordinal(Number(s.was_position))}`,
  }));
  return {
    binder: typeof payload?.binder === "string" ? payload.binder : "",
    edition: Number(payload?.edition_number) || null,
    volumes: new Set(rows.map((r) => r.volume)).size,
    rows,
    checkCovers: raw.some((s) => s.cover_sheet && s.tab !== s.was_tab),
  };
}
