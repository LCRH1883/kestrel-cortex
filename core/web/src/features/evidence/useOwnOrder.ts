import { useState } from "react";
import type { EvidenceRow } from "@caseorg/api-client/api";
import { inOwnOrder, placeRows, type Place } from "@caseorg/ui/lists/ownOrder";
import { useEvidenceViewsQuery } from "./SavedEvidenceViews";
import { SAVED_PARAM } from "./savedViews";

/** "My own order" for the files list: the open saved view's order, or the one being made here until it is saved. */
export function useOwnOrder(username: string | undefined, code: string, params: URLSearchParams) {
  const active = params.get("sort") === "custom";
  const opened = params.get(SAVED_PARAM);
  const views = useEvidenceViewsQuery(username, code);
  // Unsaved changes belong to the view they were made in (null: no view open).
  const [draft, setDraft] = useState<{ view: string | null; order: string[] }>();
  const unsaved = active && draft?.view === opened ? draft.order : undefined;
  const saved = views.data?.find((v) => String(v.id) === opened)?.definition.order;
  const order = active ? unsaved ?? saved ?? [] : [];
  return {
    active, order, unsaved: !!unsaved,
    apply: (rows: EvidenceRow[]) => (active ? inOwnOrder(rows, order, (r) => r.label) : rows),
    /** Start from what the list shows now. */
    start: (shown: string[]) => setDraft({ view: opened, order: placeRows([], shown, [], "top") }),
    move: (shown: string[], labels: string[], to: Place<string>) =>
      setDraft({ view: opened, order: placeRows(order, shown, labels, to) }),
    /** The order is saved now (or dropped): read it from the view again. */
    clear: () => setDraft(undefined),
  };
}
