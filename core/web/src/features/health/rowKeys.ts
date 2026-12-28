import type { KeyboardEvent } from "react";

/** Keys on a table row: Enter or Space selects it; the up and down arrows move to the next row and select that one. */
export function rowKeys(e: KeyboardEvent<HTMLElement>, select: () => void) {
  if (e.defaultPrevented || e.target !== e.currentTarget) return;
  if (e.key === "Enter" || e.key === " ") {
    e.preventDefault();
    select();
  } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    const rows = [...(e.currentTarget.closest("table")?.querySelectorAll<HTMLElement>("tbody tr[tabindex]") ?? [])];
    const next = rows[rows.indexOf(e.currentTarget) + (e.key === "ArrowDown" ? 1 : -1)];
    next?.focus();
    next?.click();
  }
}
