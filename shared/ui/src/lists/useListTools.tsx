import { useListSetting } from "./useListSetting";
import { EllipsisOutlined, FilterOutlined, SortAscendingOutlined, SortDescendingOutlined } from "@caseorg/ui/icons";
import { Button, Input, Popover, Select, Space } from "antd";
import { useState } from "react";
import { countLine } from "./gridColumns";
import { defaultView, listRows, type Fields, type View } from "./order";

export function useListTools<T>(source: T[], fields: Fields<T>, name: string,
  apply: (source: T[], fields: Fields<T>, view: View) => T[] = listRows,
) {
  const [stored, setView] = useListSetting(`view:${name}`, defaultView);
  const view = {
    ...stored,
    sort: Object.hasOwn(fields, stored.sort) ? stored.sort : "",
    filters: Object.fromEntries(Object.entries(stored.filters).filter(([key, value]) =>
      Object.hasOwn(fields, key) && typeof value === "string")),
  };
  const [open, setOpen] = useState(false);

  const keys = Object.keys(fields);
  const active = !!view.sort || !!view.query.trim() || Object.values(view.filters).some(value => value.trim());
  const rows = active ? apply(source, fields, view) : source;
  const reset = () => setView(defaultView);
  const changeSort = (sort: string) => setView({ ...view, sort, descending: false });
  const toggle = () => setView({ ...view, descending: !view.descending });
  const panel = (
    <div style={{ display: "grid", gap: 8, width: 248, maxHeight: "65vh", overflowY: "auto" }}>
      <Input allowClear placeholder="Search all fields" aria-label={`Search all fields in ${name}`}
        value={view.query} onChange={e => setView({ ...view, query: e.target.value })} />
      <strong>Sort by</strong>
      <Space.Compact block>
        <Select aria-label="Sort by" value={view.sort} onChange={changeSort} style={{ flex: 1 }}
          options={["", ...keys].map(value => ({ value, label: value || "Default order" }))} />
        <Button disabled={!view.sort} onClick={toggle}
          aria-label={view.descending ? "Sort ascending" : "Sort descending"}
          title={view.descending ? "Descending · switch to ascending" : "Ascending · switch to descending"}
          icon={view.descending ? <SortDescendingOutlined /> : <SortAscendingOutlined />} />
      </Space.Compact>
      <strong>Filter by</strong>
      {keys.map(key => (
        <Input key={key} allowClear placeholder={key} prefix={<span className="muted">{view.filters[key] ? key : ""}</span>}
          aria-label={`Filter by ${key}`}
          value={view.filters[key] ?? ""}
          onChange={e => setView({ ...view, filters: { ...view.filters, [key]: e.target.value } })} />
      ))}
      <Space>
        <span className="muted" aria-live="polite">{rows.length} of {source.length}</span>
        <Button size="small" onClick={reset} disabled={!active}>Reset</Button>
        <Button size="small" type="primary" onClick={() => setOpen(false)}>Done</Button>
      </Space>
    </div>
  );
  function trigger(currentPage = false) {
    const label = `Sort and filter ${name}`;
    return (
      <Popover trigger="click" placement="bottomLeft" open={open} onOpenChange={setOpen}
        title={currentPage ? "Sort & filter · Current page" : "Sort & filter"} content={panel}>
        <Button size="small" type="text" icon={active ? <FilterOutlined /> : <EllipsisOutlined />}
          title={active ? `${label} · ${rows.length} of ${source.length}` : label}
          aria-label={label} aria-expanded={open} />
      </Popover>
    );
  }
  const controls = trigger();
  function heading(key: string) {
    const current = view.sort === key;
    return <button type="button" style={{ font: "inherit", color: "inherit", border: 0, background: "none", padding: 0, cursor: "pointer", textAlign: "left" }}
      title={`Sort by ${key}`} onClick={() => current ? toggle() : changeSort(key)}>
      {key} {current ? (view.descending ? <SortDescendingOutlined /> : <SortAscendingOutlined />) : null}
    </button>;
  }
  /** "18 of 212 events" for the rows the view shows. */
  const count = (noun: [string, string]) => countLine(rows.length, source.length, noun);
  return { rows, controls, trigger, heading, reset, active, count, sort: view.sort,
    clearFilters: () => setView({ ...view, query: "", filters: {} }), clearSort: () => changeSort("") };
}
