import type { GapRow } from "../insights/types";

/** A gap target as "<local id> <label>", without repeating the local id when the label already starts with it. */
export function TargetText({ t }: { t: GapRow["target"] }) {
  const id = t.local_id;
  const label = id && t.label.startsWith(`${id} `) ? t.label.slice(id.length + 1) : t.label;
  return (
    <>
      {id && <span className="id">{id} </span>}
      {label}
    </>
  );
}
