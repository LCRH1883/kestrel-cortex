/** An "Order for a list" suggestion as the Inbox shows it. Pure, so it can be tested with node --test. */

export interface ListOrderRow {
  id: string;
  /** "EV-0042 Site photographs", an event's wording, or that this reader may not see what it is. */
  name: string;
  date: string;
}

export function listOrderView(payload: Record<string, unknown> | null | undefined): {
  list: string;
  rows: ListOrderRow[];
  /** Records gone, or not on this copy, since the suggestion was made. */
  missing: number;
} {
  const chronology = payload?.list === "chronology";
  const raw = Array.isArray(payload?.rows) ? (payload.rows as Record<string, unknown>[]) : [];
  return {
    list: chronology ? "Chronology" : "Evidence",
    rows: raw.map((r) => ({
      id: String(r.id),
      name: r.withheld
        ? chronology ? "An event you cannot open here" : "A document you cannot open here"
        : [chronology ? "" : r.id, r.title].filter(Boolean).join(" "),
      date: typeof r.date === "string" ? r.date : "",
    })),
    missing: Number(payload?.missing) || 0,
  };
}
