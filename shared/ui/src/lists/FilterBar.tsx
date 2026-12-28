/**
 * FilterBar: the one bar under a list screen's view tabs. Search, a removable pill per filter, "+ Filter", "Clear all",
 * and a trailing slot for the count, sort, layout switch and Columns. It replaces the left filter panel.
 *
 * Adoption (list screens):
 *   const fields: FacetField[] = [
 *     { key: "kind", label: "Kind", section: "File", multiple: false,
 *       options: kinds.map(([k, n]) => ({ value: k, label: kindLabel(k), count: n })) },
 *     { key: "tag", label: "Tag", section: "Tags", options: tags.map(([t, n]) => ({ value: t, label: t, count: n })) },
 *   ];
 *   <FilterBar label="Evidence filters"
 *     search={{ value: q, onChange: setQ, placeholder: "Search files", label: "Search evidence" }}
 *     fields={fields} value={{ kind: kind ? [kind] : [], tag: tags }}
 *     onChange={(next, key) => setParam(key, next[key])}      // next = every field's values; key = the field changed
 *     pills={[{ key: "group", text: "Group: EV-0012", onRemove: exitGroup }]}   // optional: other filters as pills
 *     onClearAll={clearEverything}                             // shown while anything filters
 *     trailing={<>{count} <SortControl …/> <ColumnsMenu …/></>} />
 *
 * - Sections: fields sharing a `section` sit under one heading; a section of one field shows only the heading.
 * - Fields: each option may carry a count (rows it would show). `multiple: false` makes a field single-select,
 *   for screens whose URL keeps one value per key. Keep the field `key` the same as the screen's query key.
 * - Operator filters ("Issue: any of A2"): pass `rows` instead of (or as well as) `fields`; they render with
 *   FilterPills and its own "+ Filter" (both buttons read "+ Filter" and are named "Add filter").
 * - Every pill is text ("Kind: Email") with a × button named "Remove filter Kind: Email"; never colour alone.
 * - Narrow windows: the bar wraps, so every filter stays reachable without a left panel.
 * - Pure helpers (pill text, toggle, remove, sections) live in listBar.ts.
 * - Styles: .filter-bar, .filter-pill, .filter-menu in shell/parts.css.
 */
import { PlusOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { Button, Checkbox, Input, Popover } from "antd";
import { useState, type ReactNode } from "react";
import { FilterPills } from "./FilterPills";
import type { FilterField, FilterRow } from "./filterRows";
import { facetPills, facetSections, removeFacet, toggleFacet, type FacetField, type FacetValue } from "./listBar";

export type { FacetField, FacetOption, FacetValue } from "./listBar";

export interface FilterBarProps {
  /** Accessible name of the bar, e.g. "Evidence filters". */
  label: string;
  search?: { value: string; onChange: (value: string) => void; placeholder?: string; label: string };
  fields?: FacetField[];
  value?: FacetValue;
  onChange?: (next: FacetValue, key: string) => void;
  /** Other filters the screen keeps itself, shown as removable pills. */
  pills?: { key: string; text: string; onRemove: () => void }[];
  /** Operator filters (field, any of / all of / none of / empty, values), shown with FilterPills. */
  rows?: { fields: FilterField[]; value: FilterRow[]; onChange: (rows: FilterRow[]) => void };
  onClearAll?: () => void;
  trailing?: ReactNode;
}

export function FilterBar({ label, search, fields = [], value = {}, onChange, pills = [], rows, onClearAll, trailing }: FilterBarProps) {
  const [open, setOpen] = useState(false);
  const shown = facetPills(fields, value);
  const filtering = shown.length + pills.length + (rows?.value.length ?? 0) > 0 || !!search?.value.trim();
  const menu = (
    <div className="filter-menu" role="group" aria-label="Filter by"
      onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setOpen(false); } }}>
      {facetSections(fields).map(({ section, fields: list }) => (
        <div key={section || "-"} className="filter-menu-section">
          {section && <div className="filter-menu-heading">{section}</div>}
          {list.map((field) => (
            <fieldset key={field.key} className="filter-menu-field">
              {/* A section with one field is already named by its heading. */}
              <legend className={section && list.length === 1 ? "sr-only" : undefined}>{field.label}</legend>
              {!field.options.length && <span className="filter-menu-none">Nothing to choose yet</span>}
              {field.options.map((o) => (
                <Checkbox key={o.value} checked={(value[field.key] ?? []).includes(o.value)}
                  onChange={() => onChange?.(toggleFacet(value, field, o.value), field.key)}>
                  <span className="filter-menu-option">
                    <span>{o.label}</span>
                    {/* The space keeps the name readable as text: "PDF 3". */}
                    {o.count !== undefined && <>{" "}<span className="filter-menu-count">{o.count}</span></>}
                  </span>
                </Checkbox>
              ))}
            </fieldset>
          ))}
        </div>
      ))}
    </div>
  );

  return (
    <div className="filter-bar" role="group" aria-label={label}>
      {search && (
        <Input size="small" allowClear className="filter-bar-search" aria-label={search.label}
          placeholder={search.placeholder ?? "Search"} value={search.value}
          prefix={<SearchOutlined aria-hidden style={{ color: "var(--c-text-3)" }} />}
          onChange={(e) => search.onChange(e.target.value)} />
      )}
      {shown.map((p) => (
        <span key={p.key} className="filter-pill">
          <span>{p.text}</span>
          <button type="button" className="filter-pill-x" aria-label={`Remove filter ${p.text}`}
            onClick={() => onChange?.(removeFacet(value, p.key), p.key)}>×</button>
        </span>
      ))}
      {pills.map((p) => (
        <span key={p.key} className="filter-pill">
          <span>{p.text}</span>
          <button type="button" className="filter-pill-x" aria-label={`Remove filter ${p.text}`} onClick={p.onRemove}>×</button>
        </span>
      ))}
      {rows && <FilterPills fields={rows.fields} value={rows.value} onChange={rows.onChange} label={`${label}: conditions`} hideClear />}
      {fields.length > 0 && (
        <Popover trigger="click" open={open} onOpenChange={setOpen} content={menu} placement="bottomLeft"
          arrow={false} destroyOnHidden>
          <Button size="small" type="link" className="filter-bar-add" icon={<PlusOutlined aria-hidden />}
            aria-label="Add filter"
            aria-haspopup="dialog" aria-expanded={open}>
            Filter
          </Button>
        </Popover>
      )}
      {filtering && onClearAll && <Button size="small" type="text" onClick={onClearAll}>Clear all</Button>}
      {trailing && <span className="filter-bar-trailing">{trailing}</span>}
    </div>
  );
}
