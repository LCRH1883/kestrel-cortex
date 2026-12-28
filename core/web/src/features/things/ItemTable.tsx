import { useLayoutEffect, useRef, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { fitColumns } from "./fitColumns";
import "./itemTable.css";

export interface ItemColumn<T> {
  key: string;
  /** The heading: words, or `tools.heading(…)` where the column sorts. */
  title: ReactNode;
  /** Pixels; a column without a width shares what is left. */
  width?: number;
  /** Steps aside when the list is narrower than this. */
  from?: 480 | 600 | 720 | 860;
  render: (row: T) => ReactNode;
}

export interface ItemGroup<T> {
  key: string;
  title: ReactNode;
  rows: T[];
  /** Shown under the heading when the group holds nothing. */
  empty?: ReactNode;
}

/**
 * A plain list of case items: a heading row, then one row per item. The item's name is the row's button (Enter opens it,
 * the up and down arrows move between rows); a click anywhere else on the row opens it too, except on a link or a control.
 */
export function ItemTable<T>({ label, nameTitle, rows = [], groups, rowKey, name, sub, icon, columns: allColumns = [], selected, onOpen,
  menu, rightClickOnly, menuName, before, first, rowClass, className = "" }: {
  /** Accessible name of the table. */
  label: string;
  /** Heading of the name column. */
  nameTitle: ReactNode;
  rows?: T[];
  /** Rows under headings instead of one run of rows. */
  groups?: ItemGroup<T>[];
  rowKey: (row: T) => string;
  name: (row: T) => ReactNode;
  /** A quiet second line under the name. */
  sub?: (row: T) => ReactNode;
  /** Before the name: a person's mark or a thing's icon. */
  icon?: (row: T) => ReactNode;
  columns?: ItemColumn<T>[];
  selected?: string | null;
  onOpen: (row: T) => void;
  /** The row's own actions: under ⋯ at its end, and on right-click. */
  menu?: (row: T) => ContextMenuItem[];
  /** No ⋯ on the rows, where the details panel already carries the same menu. */
  rightClickOnly?: boolean;
  /** The row's plain name for the ⋯ button. */
  menuName?: (row: T) => string;
  /** A control before the name, e.g. a tick box. */
  before?: (row: T) => ReactNode;
  /** A row above the items, e.g. to add one. */
  first?: ReactNode;
  rowClass?: (row: T) => string;
  className?: string;
}) {
  const { bind, menu: open } = useContextMenuAt();
  const dots = !!menu && !rightClickOnly;
  // By the width of the list itself, so an open details panel counts.
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(Infinity);
  useLayoutEffect(() => {
    const at = wrap.current!;
    setWidth(at.clientWidth);
    const watch = new ResizeObserver(() => setWidth(at.clientWidth));
    watch.observe(at);
    return () => watch.disconnect();
  }, []);
  const columns = fitColumns(allColumns, width, (before ? 40 : 0) + (dots ? 48 : 0));
  const span = 1 + columns.length + (before ? 1 : 0) + (dots ? 1 : 0);

  function onKey(e: KeyboardEvent<HTMLTableElement>) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    if (!(e.target as HTMLElement).classList.contains("it-open")) return;
    const all = [...e.currentTarget.querySelectorAll<HTMLElement>(".it-open")];
    const next = all[all.indexOf(e.target as HTMLElement) + (e.key === "ArrowDown" ? 1 : -1)];
    if (!next) return;
    e.preventDefault();
    next.focus();
  }
  const click = (row: T) => (e: MouseEvent<HTMLTableRowElement>) => {
    // Links, tick boxes and menus in the row do their own thing; a menu's clicks also arrive here through React's tree.
    if (!e.currentTarget.contains(e.target as Node)) return;
    if ((e.target as HTMLElement).closest("a, button, input, label, select")) return;
    onOpen(row);
  };

  const line = (row: T) => {
    const key = rowKey(row);
    const on = key === selected;
    const under = sub?.(row);
    return (
      <tr key={key} className={`it-row${on ? " is-selected" : ""}${rowClass ? ` ${rowClass(row)}` : ""}`} onClick={click(row)}
        {...(menu ? bind(() => menu(row)) : {})}>
        {before && <td className="it-before">{before(row)}</td>}
        <td className="it-name">
          <div>
            {icon?.(row)}
            <span className="it-name-text">
              <button type="button" className="it-open" aria-current={on ? "true" : undefined} onClick={() => onOpen(row)}>{name(row)}</button>
              {under && <span className="it-sub">{under}</span>}
            </span>
          </div>
        </td>
        {columns.map((c) => <td key={c.key}>{c.render(row)}</td>)}
        {dots && <td className="it-more"><MoreMenu label={`More for ${menuName?.(row) ?? key}`} items={menu!(row)} /></td>}
      </tr>
    );
  };

  return (
    <div ref={wrap} className={`it-wrap ${className}`}>
      {open}
      <table className="it" aria-label={label} onKeyDown={onKey}>
        <thead>
          <tr>
            {before && <th className="it-before"><span className="sr-only">Mark</span></th>}
            <th scope="col">{nameTitle}</th>
            {columns.map((c) => (
              <th key={c.key} scope="col" style={c.width ? { width: c.width } : undefined}>{c.title}</th>
            ))}
            {dots && <th className="it-more"><span className="sr-only">More</span></th>}
          </tr>
        </thead>
        {first && <tbody><tr className="it-first"><td colSpan={span}>{first}</td></tr></tbody>}
        {groups ? groups.map((g) => (
          <tbody key={g.key}>
            <tr className="it-group"><th colSpan={span} scope="rowgroup">{g.title}</th></tr>
            {g.rows.map(line)}
            {!g.rows.length && g.empty && <tr className="it-none"><td colSpan={span}>{g.empty}</td></tr>}
          </tbody>
        )) : <tbody>{rows.map(line)}</tbody>}
      </table>
    </div>
  );
}

/** A person's or an organization's two letters before their name. */
export function NameMark({ name, square }: { name: string; square?: boolean }) {
  const words = name.replace(/[^\p{L}\p{N}\s]/gu, " ").split(/\s+/).filter(Boolean);
  const letters = (words.length > 1 ? words[0][0] + words[words.length - 1][0] : (words[0] ?? "?").slice(0, 2)).toUpperCase();
  return <span className={`it-mark${square ? " it-mark--square" : ""}`} aria-hidden>{letters}</span>;
}

/** An icon in a small tile before a name. */
export function IconMark({ children }: { children: ReactNode }) {
  return <span className="it-mark it-mark--square" aria-hidden>{children}</span>;
}
