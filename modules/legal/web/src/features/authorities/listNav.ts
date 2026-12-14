import type { KeyboardEvent } from "react";
import { LIST_ROW_SELECTOR } from "@caseorg/ui/shell/parts";

/** ↑/↓ move through a list of ListRows; the focused row is selected. */
export function arrowNav(e: KeyboardEvent<HTMLElement>) {
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const rows = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>(LIST_ROW_SELECTOR));
  if (!rows.length) return;
  e.preventDefault();
  const at = rows.indexOf(document.activeElement as HTMLButtonElement);
  const next = rows[Math.max(0, Math.min(rows.length - 1, at < 0 ? 0 : at + (e.key === "ArrowDown" ? 1 : -1)))];
  next.focus();
  next.click();
}
