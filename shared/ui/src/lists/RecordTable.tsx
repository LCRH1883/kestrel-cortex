import { Button, Table, type TableProps } from "antd";
import type { ColumnType } from "antd/es/table";
import { useState, type ReactNode } from "react";
import { useListSetting } from "./useListSetting";
import { ColumnResizeHandle } from "../shell/ColumnResizeHandle";
import { ColumnChooser } from "./ColumnChooser";
import { arrange, clampWidth, countLine, setWidth, type GridColumnDef, type GridLayout } from "./gridColumns";
import type { Fields } from "./order";
import { useListTools } from "./useListTools";
import "./grid.css";

/** A grid: chosen, ordered, resizable and pinnable columns, a row height and an "N of M" count line.
 * Columns are matched to ``defs`` by their ``key``. */
export interface GridOptions {
  defs: GridColumnDef[];
  layout: GridLayout;
  onLayoutChange: (layout: GridLayout) => void;
  /** Singular and plural, for the count line: ["event", "events"]. */
  noun: [string, string];
  /** The M in "N of M"; defaults to the rows given. */
  total?: number;
  /** Extra controls on the count line (search, sort…). */
  toolbar?: ReactNode;
}

type Props<T extends object> = TableProps<T> & {
  listName: string;
  isSelected?: (row: T) => boolean;
  /** Accessors for rendered cells. Never search arbitrary properties of a record. */
  fields?: Fields<T>;
  grid?: GridOptions;
  /** The built-in "Sort and filter" popover on the first heading (default on). */
  listTools?: boolean;
};

function gridColumns<T>(columns: NonNullable<TableProps<T>["columns"]>, grid: GridOptions) {
  const byKey = new Map(columns.map((col) => [String(col.key ?? ""), col]));
  const shown = arrange(grid.defs, grid.layout).flatMap((def) => {
    const col = byKey.get(def.key);
    if (!col) return [];
    const resize = (width: number) => grid.onLayoutChange(setWidth(grid.defs, grid.layout, def.key, width));
    const title = typeof col.title === "function" ? col.title : (
      <div className="grid-th">
        <span className="grid-th-label">{col.title as ReactNode}</span>
        {def.pinned && <span className="sr-only"> (pinned)</span>}
        <ColumnResizeHandle label={def.title} width={def.width} defaultWidth={def.defaultWidth}
          min={clampWidth(def, 0)} max={clampWidth(def, Number.MAX_SAFE_INTEGER)}
          className="grid-col-resizer" onResize={(width) => resize(width)} />
      </div>
    );
    return [{ ...col, title, width: def.width, fixed: def.pinned ? ("left" as const) : undefined } as ColumnType<T>];
  });
  // Columns the grid does not manage (row actions) stay at the end.
  const unmanaged = columns.filter((col) => !grid.defs.some((d) => d.key === String(col.key ?? "")));
  return [...shown, ...unmanaged];
}

/** Apply the view before the table paginates, preserving row keys and actions. */
export function RecordTable<T extends object>({
  listName, isSelected, fields, dataSource, columns = [], grid, listTools = true, ...props
}: Props<T>) {
  const available: Fields<T> = {};
  for (const col of columns) {
    if (typeof col.title !== "string" || !col.title || !("dataIndex" in col)) continue;
    const key = col.dataIndex;
    if (typeof key !== "string") continue;
    available[col.title] = row => {
      const value = row[key as keyof T];
      return typeof value === "number" || typeof value === "string" ? value : null;
    };
  }
  Object.assign(available, fields);
  const tools = useListTools(Array.from(dataSource ?? []), available, listName);
  const managed = grid ? gridColumns(columns, grid) : columns;
  const headers = managed.map(col => {
    const title = col.title;
    return typeof title === "string" && Object.hasOwn(available, title)
      ? { ...col, title: tools.heading(title) } : col;
  });
  const first = listTools ? headers.findIndex(col => !!col.title && typeof col.title !== "function") : -1;
  const currentPage = !!props.pagination && (props.pagination.total ?? 0) > (dataSource?.length ?? 0);
  if (first !== -1) {
    const col = headers[first];
    const title = col.title;
    if (typeof title !== "function") {
      headers[first] = { ...col, title: <>{title} {tools.trigger(currentPage)}</> };
    }
  }
  // Keep sorting, filtering and action columns intact on tables without a grid layout.
  const [widths, setWidths] = useListSetting<Record<string, number>>(`widths:${listName}`, {});
  const [drag, setDrag] = useState<{ key: string; width: number } | null>(null);
  let totalWidth = 0;
  if (!grid) headers.forEach((header, index) => {
    const col = columns[index];
    const label = col.title;
    const initial = typeof col.width === "number" ? col.width : 200;
    if (!label || typeof label !== "string" || "children" in col) {
      totalWidth += initial;
      return;
    }
    const key = String(col.key ?? label);
    const saved = drag?.key === key ? drag.width : widths[key];
    const width = Number.isFinite(saved) ? Math.max(48, Math.min(1200, saved)) : initial;
    totalWidth += width;
    headers[index] = { ...header, width, title: (
      <div className="grid-th">
        <span className="grid-th-label">{header.title as ReactNode}</span>
        <ColumnResizeHandle label={label} width={width} defaultWidth={initial} min={48} max={1200}
          className="grid-col-resizer" onResize={(value, commit) => {
            if (!commit) return setDrag({ key, width: value });
            setWidths(prev => ({ ...prev, [key]: value }));
            setDrag(null);
          }} />
      </div>
    ) };
  });
  const rows = first === -1 ? dataSource : tools.rows;
  const selected = isSelected && dataSource?.find(isSelected);
  const hidden = selected && !rows?.includes(selected);
  const noMatches = !!dataSource?.length && !rows?.length;
  const clear = <Button type="link" size="small" onClick={tools.clearFilters}>Clear filters</Button>;
  const size = grid ? (grid.layout.density === "compact" ? "small" : "middle") : props.size;
  return <>
    {grid && (
      <div className="grid-bar">
        <span className="grid-count" role="status" aria-live="polite">
          {countLine(rows?.length ?? 0, grid.total ?? dataSource?.length ?? 0, grid.noun)}
        </span>
        {grid.toolbar}
        <span className="grid-bar-fill" />
        <ColumnChooser defs={grid.defs} layout={grid.layout} onChange={grid.onLayoutChange} listName={listName} rowHeight />
      </div>
    )}
    {hidden && <div role="status">The open record is hidden by the current filters. {clear}</div>}
    <Table<T> {...props} size={size} tableLayout={grid ? props.tableLayout : "fixed"} columns={headers} dataSource={rows}
      scroll={grid ? { x: "max-content", ...props.scroll } : { ...props.scroll, x: totalWidth }}
      locale={noMatches && !hidden ? { ...props.locale, emptyText: <span role="status">
        {currentPage ? "No matches on this page." : "No matching records."} {clear}
      </span> } : hidden && noMatches ? { ...props.locale, emptyText: "No matching records." } : props.locale} />
  </>;
}
