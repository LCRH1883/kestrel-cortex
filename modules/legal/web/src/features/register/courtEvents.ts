import type { ProceduralEventRow } from "./types";

/** The Court timeline's tabs; every other kind of event is a choice under "+ Filter". */
export const EVENT_TABS = [
  { key: "", label: "All events" },
  { key: "filed", label: "Filings" },
  { key: "served", label: "Service" },
  { key: "heard", label: "Hearings" },
  { key: "entered", label: "Orders" },
];

export const EVENT_KINDS = [
  { value: "filed", label: "Filings" },
  { value: "served", label: "Service events" },
  { value: "received", label: "Correspondence deliveries" },
  { value: "filing_returned", label: "Registry returns" },
  { value: "sworn", label: "Sworn / affirmed" },
  { value: "issued", label: "Issued" },
  { value: "heard", label: "Hearings" },
  { value: "adjourned", label: "Adjournments" },
  { value: "pronounced", label: "Pronouncements" },
  { value: "entered", label: "Entered orders" },
  { value: "amended_orally", label: "Oral amendments" },
  { value: "struck_in_part", label: "Struck out in part" },
  { value: "struck_out", label: "Struck out" },
  { value: "withdrawn", label: "Withdrawn or discontinued" },
  { value: "replaced", label: "Replaced by another document" },
  { value: "reinstated", label: "Put back in force" },
  { value: "direction", label: "Court directions" },
  { value: "complied", label: "Compliance / production" },
  { value: "note", label: "Procedural notes" },
];

export const CLASS_FILTERS = [
  { value: 1, label: "1. Pleadings and originating documents" },
  { value: 2, label: "2. Applications and hearing arrangements" },
  { value: 3, label: "3. Evidence and discovery" },
  { value: 4, label: "4. Case management, service and registry" },
  { value: 5, label: "5. Written argument and legal authorities" },
  { value: 6, label: "6. Trial and hearing records" },
  { value: 7, label: "7. Decisions, orders and directions" },
  { value: 8, label: "8. Resolution, costs and post-judgment" },
];

/** The tab a chosen kind belongs to: its own, or All events with the kind shown as a filter. */
export const eventTab = (kind: string) => (EVENT_TABS.some((t) => t.key === kind) ? kind : "");

/** How many events there are of each kind. */
export function kindCounts(events: readonly Pick<ProceduralEventRow, "event_kind">[]): Map<string, number> {
  const counts = new Map<string, number>();
  for (const e of events) counts.set(e.event_kind, (counts.get(e.event_kind) ?? 0) + 1);
  return counts;
}

/** A filed pleading's name on the strip: its tick already says "Filed". */
export function filedTitle(title: string): string {
  const name = title.trim().replace(/^filed[\s:]+(?=\S)/i, "");
  return name ? name[0].toUpperCase() + name.slice(1) : title;
}

/** The last few pleadings filed, oldest first: the marks before "You are here". */
export function filedPleadings(
  events: readonly Pick<ProceduralEventRow, "id" | "event_kind" | "event_date" | "family_class">[], today: string, most = 3,
): number[] {
  return events
    .filter((e) => e.event_kind === "filed" && e.family_class === 1 && !!e.event_date && e.event_date <= today)
    .sort((a, b) => a.event_date!.localeCompare(b.event_date!) || a.id - b.id)
    .slice(-most)
    .map((e) => e.id);
}
