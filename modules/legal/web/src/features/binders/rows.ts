import type { HTMLAttributes, KeyboardEvent, MouseEvent } from "react";

/**
 * Props for a selectable table row: click or Enter/Space selects it, ↑/↓ move to the
 * neighbouring row and select it. Selection shows as `aria-current` (styled in binders.css).
 */
export function selectableRow(selected: boolean, onSelect: () => void): HTMLAttributes<HTMLElement> {
  return {
    tabIndex: 0,
    "aria-current": selected ? "true" : undefined,
    className: selected ? "u4-row-selected" : undefined,
    onClick: onSelect,
    onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
      if (e.target !== e.currentTarget) return; // keys inside a button in the row
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        onSelect();
      } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        let next = (e.key === "ArrowDown" ? e.currentTarget.nextElementSibling : e.currentTarget.previousElementSibling) as HTMLElement | null;
        // antd adds a hidden measure row; skip rows that cannot take focus.
        while (next && next.tabIndex < 0) {
          next = (e.key === "ArrowDown" ? next.nextElementSibling : next.previousElementSibling) as HTMLElement | null;
        }
        if (next) {
          next.focus();
          next.click();
        }
      }
    },
  };
}

type Bound = { onContextMenu: (e: MouseEvent<HTMLElement>) => void; onKeyDown: (e: KeyboardEvent<HTMLElement>) => void };

/** Table row props (`selectableRow`) plus a context menu, both key handlers kept. */
export function withMenu(row: HTMLAttributes<HTMLElement>, menu: Bound): HTMLAttributes<HTMLElement> {
  return {
    ...row,
    onContextMenu: menu.onContextMenu,
    onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
      menu.onKeyDown(e);
      if (!e.defaultPrevented) row.onKeyDown?.(e);
    },
  };
}
