import { useRef, type DragEvent, type ReactNode } from "react";
import type { ContextMenuItem } from "../menus/ContextMenu";
import type { Place } from "./ownOrder";
import "./rowOrder.css";

/** The row menu's "Move" entries, shown while a list is in the person's own order. `others`: ticked rows that can be
 * brought to this one. */
export function moveItems<K>(key: K, { shown, moving, others, onMove }: {
  shown: K[];
  /** The rows the entries act on: this one, or every ticked row when this one is ticked. */
  moving: K[];
  others: K[];
  onMove: (keys: K[], to: Place<K>) => void;
}): ContextMenuItem {
  const many = moving.length > 1;
  const go = (to: Place<K>) => () => onMove(moving, to);
  const atTop = !many && shown[0] === key;
  const atEnd = !many && shown[shown.length - 1] === key;
  return {
    key: "own-order", label: many ? `Move ${moving.length} rows in the list` : "Move in the list",
    children: [
      { key: "own-order-up", label: "Up", disabled: atTop, onSelect: go("up") },
      { key: "own-order-down", label: "Down", disabled: atEnd, onSelect: go("down") },
      { key: "own-order-top", label: "To the top", disabled: atTop, onSelect: go("top") },
      { key: "own-order-bottom", label: "To the bottom", disabled: atEnd, onSelect: go("bottom") },
      ...(others.length ? [{ key: "own-order-here", label: `Put the ${others.length === 1 ? "ticked row" : `${others.length} ticked rows`} above this`,
        onSelect: () => onMove(others, { before: key }) }] : []),
    ],
  };
}

/** Drag rows by a grip to put them in order. The row's menu does the same without a mouse. */
export function useRowOrder<K extends string | number>(enabled: boolean, onDrop: (key: K, to: Place<K>) => void) {
  const dragging = useRef<K | null>(null);
  const clear = (row: HTMLElement) => row.classList.remove("row-drop-before", "row-drop-after");
  const below = (e: DragEvent<HTMLElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    return e.clientY > box.top + box.height / 2;
  };
  const grip = (key: K): ReactNode => enabled && (
    <span className="row-grip" draggable aria-hidden title="Drag to move, or use Move in the list in the row's menu"
      onClick={(e) => e.stopPropagation()}
      onDragStart={(e) => {
        dragging.current = key;
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", String(key));
        const row = e.currentTarget.closest("tr");
        if (row) e.dataTransfer.setDragImage(row, 12, 12);
      }}
      onDragEnd={() => { dragging.current = null; }}>⠿</span>
  );
  const rowProps = (key: K) => enabled ? {
    onDragOver: (e: DragEvent<HTMLElement>) => {
      if (dragging.current === null) return;
      e.preventDefault();
      const after = below(e);
      e.currentTarget.classList.toggle("row-drop-after", after);
      e.currentTarget.classList.toggle("row-drop-before", !after);
    },
    onDragLeave: (e: DragEvent<HTMLElement>) => clear(e.currentTarget),
    onDrop: (e: DragEvent<HTMLElement>) => {
      clear(e.currentTarget);
      const moved = dragging.current;
      dragging.current = null;
      if (moved === null) return;
      e.preventDefault();
      if (moved !== key) onDrop(moved, below(e) ? { after: key } : { before: key });
    },
  } : {};
  return { grip, rowProps };
}
