import { defaultView, type View } from "@caseorg/ui/lists/order";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import type { PartySelection } from "@caseorg/ui/parties/api";
import type { PartyGroupOption, PartyOption } from "@caseorg/ui/parties/PartySelect";
import { partyGroupLabel } from "@caseorg/ui/parties/selection";
import { useCallback, useState, type KeyboardEvent } from "react";
import "./courtLists.css";

/** The width of an element, so a table can leave out its less-used columns; 0 until it is measured. */
export function useWidth(): [(element: HTMLElement | null) => void, number] {
  const [width, setWidth] = useState(0);
  const watch = useCallback((element: HTMLElement | null) => {
    if (!element) return;
    const resize = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    resize.observe(element);
    return () => resize.disconnect();
  }, []);
  return [watch, width];
}

/** The "Search all fields" text of a list's own Sort & filter (useListTools), so the filter bar's search box edits it. */
export function useListSearch(name: string): [string, (query: string) => void] {
  const [view, setView] = useListSetting<View>(`view:${name}`, defaultView);
  return [view.query, (query) => setView((v) => ({ ...v, query }))];
}

/** Table rows by keyboard: Tab reaches a row, Enter or Space opens it, the up and down arrows move along the rows. */
export function rowKeys(open: () => void, own?: (e: KeyboardEvent<HTMLElement>) => void) {
  return {
    tabIndex: 0,
    onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
      own?.(e);
      if (e.defaultPrevented || e.target !== e.currentTarget) return;
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        open();
      } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        const rows = [...(e.currentTarget.closest("[data-court-list]")?.querySelectorAll<HTMLElement>("tr[tabindex='0']") ?? [])];
        const next = rows[rows.indexOf(e.currentTarget) + (e.key === "ArrowDown" ? 1 : -1)];
        if (!next) return;
        e.preventDefault();
        next.focus();
      }
    },
  };
}

/** The chosen parties and groups in words, for a pill: "Lee, All defendants". */
export function partyWords(value: PartySelection, parties: PartyOption[], groups: PartyGroupOption[]): string {
  return [
    ...value.group_ids.map((id) => {
      const group = groups.find((g) => g.id === id);
      return group ? partyGroupLabel(group) : `Group ${id}`;
    }),
    ...value.party_ids.map((id) => {
      const party = parties.find((p) => p.id === id);
      return party?.short_name || party?.name || `Party ${id}`;
    }),
  ].join(", ");
}
