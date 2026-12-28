import { ArrowDownOutlined, ArrowUpOutlined, HolderOutlined, PushpinOutlined } from "@caseorg/ui/icons";
import { Button, Checkbox, Input, Popover } from "antd";
import { useEffect, useRef, useState } from "react";
import { FocusPanel } from "./FocusPanel";
import {
  chooserMatches, moveColumn, placeColumn, togglePin, toggleColumn, type GridColumnDef, type GridLayout,
} from "./gridColumns";

/** Columns: search, tick to show, move up or down (or drag), pin to keep a column in view; and the row height.
 * Every action has a button, so it works by keyboard alone; dragging is a shortcut for the arrows. */
export function ColumnChooser({ defs, layout, onChange, listName, rowHeight }: {
  defs: GridColumnDef[];
  layout: GridLayout;
  onChange: (layout: GridLayout) => void;
  listName: string;
  /** Also offer compact rows here, where the list has no Display menu of its own. */
  rowHeight?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [dragging, setDragging] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  // Pinning or moving a column reorders the rows, and a moved row loses keyboard focus: put it back.
  const panelRef = useRef<HTMLDivElement>(null);
  const refocus = useRef<string | null>(null);
  useEffect(() => {
    if (!refocus.current) return;
    const id = refocus.current;
    refocus.current = null;
    const el = panelRef.current?.querySelector<HTMLElement>(`[data-control="${id}"]`);
    if (el && !el.hasAttribute("disabled")) el.focus();
    else panelRef.current?.querySelector<HTMLElement>(`[data-row="${id.split(":")[1]}"] input`)?.focus();
  });
  useEffect(() => {
    // Every time it opens (the panel may still be mounted from last time), start in the search box.
    if (!open) return;
    const t = window.setTimeout(() => panelRef.current?.querySelector<HTMLElement>("input")?.focus(), 30);
    return () => window.clearTimeout(t);
  }, [open]);
  const act = (control: string, next: GridLayout) => {
    refocus.current = control;
    onChange(next);
  };
  const close = () => {
    setOpen(false);
    trigger.current?.focus();
  };
  const shownCount = layout.columns.length;
  // Shown columns first, in their order, then the hidden ones in the list's own order.
  const ordered = [
    ...layout.columns.map((k) => defs.find((d) => d.key === k)).filter((d): d is GridColumnDef => !!d),
    ...defs.filter((d) => !layout.columns.includes(d.key)),
  ];
  const matching = new Set(chooserMatches(defs, query).map((d) => d.key));
  const panel = (
    <FocusPanel panelRef={panelRef} onClose={close} label={`Columns of ${listName}`} className="grid-chooser"
      style={{ width: 300, maxWidth: "calc(100vw - 32px)", display: "grid", gap: 8 }}>
      <Input allowClear placeholder="Search columns" aria-label={`Search columns of ${listName}`}
        value={query} onChange={(e) => setQuery(e.target.value)} />
      <ul className="grid-chooser-list" aria-label="Columns" style={{ listStyle: "none", margin: 0, padding: 0, maxHeight: "max(120px, min(55vh, calc(100vh - 340px)))", overflowY: "auto" }}>
        {ordered.filter((d) => matching.has(d.key)).map((d) => {
          const shown = layout.columns.includes(d.key);
          const at = layout.columns.indexOf(d.key);
          const pinned = layout.pinned.includes(d.key);
          return (
            <li key={d.key} data-row={d.key} className={`grid-chooser-row${dragging === d.key ? " is-dragging" : ""}`}
              draggable={shown} style={{ display: "flex", alignItems: "center", gap: 4, padding: "2px 0" }}
              onDragStart={(e) => { setDragging(d.key); e.dataTransfer.effectAllowed = "move"; }}
              onDragEnd={() => setDragging(null)}
              onDragOver={(e) => { if (dragging && shown) e.preventDefault(); }}
              onDrop={(e) => { e.preventDefault(); if (dragging) onChange(placeColumn(layout, dragging, d.key)); setDragging(null); }}>
              <HolderOutlined aria-hidden style={{ visibility: shown ? "visible" : "hidden", cursor: "grab" }} />
              <Checkbox checked={shown} disabled={d.required} style={{ flex: 1 }}
                data-control={`show:${d.key}`} onChange={() => act(`show:${d.key}`, toggleColumn(defs, layout, d.key))}>
                {d.title}{d.required ? <span className="muted"> · always shown</span> : null}
              </Checkbox>
              <Button size="small" type="text" icon={<ArrowUpOutlined aria-hidden />} disabled={!shown || at <= 0}
                aria-label={`Move ${d.title} left`} title="Move left" data-control={`left:${d.key}`}
                onClick={() => act(`left:${d.key}`, moveColumn(layout, d.key, -1))} />
              <Button size="small" type="text" icon={<ArrowDownOutlined aria-hidden />}
                disabled={!shown || at >= shownCount - 1} aria-label={`Move ${d.title} right`} title="Move right"
                data-control={`right:${d.key}`} onClick={() => act(`right:${d.key}`, moveColumn(layout, d.key, 1))} />
              <Button size="small" type={pinned ? "default" : "text"} icon={<PushpinOutlined aria-hidden />}
                disabled={!shown} aria-pressed={pinned} aria-label={pinned ? `Unpin ${d.title}` : `Pin ${d.title}`}
                title={pinned ? "Pinned: stays in view. Unpin" : "Pin to keep in view"}
                data-control={`pin:${d.key}`} onClick={() => act(`pin:${d.key}`, togglePin(layout, d.key))}>
                {pinned ? "Pinned" : null}
              </Button>
            </li>
          );
        })}
      </ul>
      <span className="muted" role="status">{shownCount} of {defs.length} columns shown</span>
      <div className="grid-chooser-foot">
        {rowHeight ? (
          <Checkbox checked={layout.density === "compact"} data-control="rows"
            onChange={(e) => onChange({ ...layout, density: e.target.checked ? "compact" : "comfortable" })}>Compact rows</Checkbox>
        ) : <span />}
        <Button size="small" onClick={close}>Done</Button>
      </div>
    </FocusPanel>
  );
  return (
    <Popover trigger="click" placement="bottomRight" title={rowHeight ? "Columns and rows" : "Columns"} content={panel} open={open} onOpenChange={setOpen}>
      <Button ref={trigger} size="small" aria-label={`Columns of ${listName}`} aria-haspopup="dialog" aria-expanded={open}>
        Columns
      </Button>
    </Popover>
  );
}
