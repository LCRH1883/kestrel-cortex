/** Filter rows for list screens: a field, an operator and values, shown as one pill ("Issue: any of A2, A3").
 * Mirrors core/caseorg_core/platform/filter_rows.py; text compares without case. */

export type FilterOp = "any" | "all" | "none" | "empty" | "not_empty";

export interface FilterRow {
  field: string;
  op: FilterOp;
  values?: string[];
}

export interface FilterField {
  key: string;
  label: string;
  /** Values to choose from: value and the label shown for it. */
  options?: { value: string; label: string }[];
  /** Operators that make sense for the field; default all. */
  ops?: FilterOp[];
}

export const OPS: { value: FilterOp; label: string; needsValues: boolean }[] = [
  { value: "any", label: "any of", needsValues: true },
  { value: "all", label: "all of", needsValues: true },
  { value: "none", label: "none of", needsValues: true },
  { value: "empty", label: "is empty", needsValues: false },
  { value: "not_empty", label: "is not empty", needsValues: false },
];

export const needsValues = (op: FilterOp) => OPS.find((o) => o.value === op)?.needsValues ?? true;

const fold = (v: string) => v.trim().toLocaleLowerCase();

/** Whether a record whose field holds ``have`` passes one row. */
export function matches(have: readonly string[], row: FilterRow): boolean {
  const held = new Set(have.filter((v) => v !== "" && v != null).map(fold));
  const want = (row.values ?? []).map(fold);
  switch (row.op) {
    case "empty": return held.size === 0;
    case "not_empty": return held.size > 0;
    case "any": return want.some((v) => held.has(v));
    case "all": return want.every((v) => held.has(v));
    case "none": return !want.some((v) => held.has(v));
    default: return true;
  }
}

/** Every row must pass; a row still being edited (no values yet) is ignored. */
export function passes(valuesOf: (field: string) => readonly string[], rows: readonly FilterRow[]): boolean {
  return rows.every((row) => !isComplete(row) || matches(valuesOf(row.field), row));
}

export function isComplete(row: FilterRow): boolean {
  return !needsValues(row.op) || !!row.values?.length;
}

/** The pill's words: "Issue: any of A2 Late delivery, A3 Loss"; "Notes: is empty". */
export function pillText(row: FilterRow, fields: readonly FilterField[]): string {
  const field = fields.find((f) => f.key === row.field);
  const op = OPS.find((o) => o.value === row.op)?.label ?? row.op;
  const label = field?.label ?? row.field;
  if (!needsValues(row.op)) return `${label}: ${op}`;
  const names = (row.values ?? []).map((v) => field?.options?.find((o) => o.value === v)?.label ?? v);
  return `${label}: ${op} ${names.join(", ") || "…"}`;
}

/** Rows as saved: complete rows only, values without duplicates, no values for empty / not empty. */
export function cleanRows(rows: readonly FilterRow[]): FilterRow[] {
  return rows.filter(isComplete).map((row) => needsValues(row.op)
    ? { field: row.field, op: row.op, values: [...new Set(row.values)] }
    : { field: row.field, op: row.op });
}

export function setRow(rows: readonly FilterRow[], index: number, row: FilterRow | null): FilterRow[] {
  const next = [...rows];
  if (row === null) next.splice(index, 1);
  else if (index >= next.length) next.push(row);
  else next[index] = needsValues(row.op) ? row : { field: row.field, op: row.op };
  return next;
}
