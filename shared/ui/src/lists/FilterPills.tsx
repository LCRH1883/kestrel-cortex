import { CloseOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { Button, Popover, Select, Space } from "antd";
import { useRef, useState } from "react";
import { FocusPanel } from "./FocusPanel";
import { OPS, cleanRows, needsValues, pillText, setRow, type FilterField, type FilterOp, type FilterRow } from "./filterRows";

/** One pill per filter (field + operator + values) and "+ Filter" (named "Add filter"). Each pill opens its editor; × removes it.
 * Every control is a button or a select, so the bar works by keyboard alone and wraps at any zoom. */
export function FilterPills({ fields, value, onChange, label = "Filters", hideClear = false }: {
  fields: FilterField[];
  value: FilterRow[];
  onChange: (rows: FilterRow[]) => void;
  label?: string;
  /** Leave out "Clear filters" (FilterBar shows its own "Clear all"). */
  hideClear?: boolean;
}) {
  const [open, setOpen] = useState<number | null>(null);
  const [draft, setDraft] = useState<FilterRow | null>(null);

  function edit(index: number) {
    setOpen(index);
    setDraft(index < value.length ? value[index] : { field: fields[0]?.key ?? "", op: "any", values: [] });
  }
  const bar = useRef<HTMLDivElement>(null);
  function close() {
    setOpen(null);
    setDraft(null);
  }
  /** Close from the keyboard (Escape, Apply, Cancel): focus goes back to that pill, or to "Add filter". */
  function closeBack(index: number | null) {
    close();
    window.setTimeout(() => {
      const pills = bar.current?.querySelectorAll<HTMLElement>(".fp-pill-text");
      const target = index !== null && pills && index < pills.length ? pills[index]
        : bar.current?.querySelector<HTMLElement>(".fp-add");
      target?.focus();
    }, 0);
  }
  function commit() {
    if (open === null || !draft) return;
    const rows = cleanRows(setRow(value, open, draft));
    onChange(rows);
    closeBack(Math.min(open, rows.length));
  }

  const editor = draft && (
    <FocusPanel onClose={() => closeBack(open)} label={open !== null && open < value.length ? "Edit filter" : "Add filter"}
      className="fp-editor" style={{ display: "grid", gap: 8, width: 280, maxWidth: "calc(100vw - 32px)" }}>
      <label className="field-label" htmlFor="fp-field">Field</label>
      <Select id="fp-field" value={draft.field} aria-label="Filter field"
        options={fields.map((f) => ({ value: f.key, label: f.label }))}
        onChange={(field) => setDraft({ field, op: "any", values: [] })} />
      <label className="field-label" htmlFor="fp-op">Match</label>
      <Select id="fp-op" value={draft.op} aria-label="How the filter matches"
        options={OPS.filter((o) => !fields.find((f) => f.key === draft.field)?.ops
          || fields.find((f) => f.key === draft.field)?.ops?.includes(o.value))
          .map((o) => ({ value: o.value, label: o.label }))}
        onChange={(op: FilterOp) => setDraft({ ...draft, op })} />
      {needsValues(draft.op) && (
        <>
          <label className="field-label" htmlFor="fp-values">Values</label>
          <Select id="fp-values" mode={fields.find((f) => f.key === draft.field)?.options ? "multiple" : "tags"}
            aria-label="Filter values" value={draft.values ?? []} optionFilterProp="label" allowClear
            placeholder="Choose one or more"
            options={fields.find((f) => f.key === draft.field)?.options ?? []}
            onChange={(values: string[]) => setDraft({ ...draft, values })} />
        </>
      )}
      <Space>
        <Button size="small" type="primary" onClick={commit}
          disabled={needsValues(draft.op) && !draft.values?.length}>Apply</Button>
        <Button size="small" onClick={() => closeBack(open)}>Cancel</Button>
      </Space>
    </FocusPanel>
  );

  return (
    <div ref={bar} className="fp-bar" role="group" aria-label={label} style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
      {value.map((row, i) => (
        <span key={`${row.field}-${i}`} className="fp-pill">
          <Popover trigger="click" open={open === i} onOpenChange={(o) => (o ? edit(i) : close())}
            content={editor} title="Edit filter" destroyOnHidden>
            <button type="button" className="fp-pill-text" aria-label={`Edit filter ${pillText(row, fields)}`}
              aria-haspopup="dialog" aria-expanded={open === i}>
              {pillText(row, fields)}
            </button>
          </Popover>
          <button type="button" className="fp-pill-x" aria-label={`Remove filter ${pillText(row, fields)}`}
            onClick={() => { onChange(setRow(value, i, null)); closeBack(i); }}>
            <CloseOutlined aria-hidden />
          </button>
        </span>
      ))}
      <Popover trigger="click" open={open === value.length} onOpenChange={(o) => (o ? edit(value.length) : close())}
        content={editor} title="Add filter" destroyOnHidden>
        <Button className="fp-add" size="small" type="link" icon={<PlusOutlined aria-hidden />} aria-haspopup="dialog"
          aria-label="Add filter" aria-expanded={open === value.length}>Filter</Button>
      </Popover>
      {value.length > 0 && !hideClear && <Button size="small" type="text" onClick={() => { onChange([]); closeBack(null); }}>Clear filters</Button>}
    </div>
  );
}
