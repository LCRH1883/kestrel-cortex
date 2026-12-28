/**
 * "Edit first" in Inbox → AI suggestions: a proposal's fields as plain text boxes, and back. Text stays text;
 * numbers, yes/no values, lists and nested values keep their type (lists and nested values are edited as JSON).
 */
import { isIdField } from "./proposalFields.ts";

export interface EditField {
  key: string;
  text: string;
  kind: "text" | "number" | "boolean" | "json";
}

export function editFields(payload: Record<string, unknown> | null | undefined): EditField[] {
  return Object.entries(payload ?? {}).filter(([key]) => (payload?.link_basis ? key === "role" || key === "note" : !isIdField(key))).map(([key, v]) => {
    if (v === null || v === undefined || typeof v === "string") return { key, text: v ?? "", kind: "text" };
    if (typeof v === "number") return { key, text: String(v), kind: "number" };
    if (typeof v === "boolean") return { key, text: v ? "true" : "false", kind: "boolean" };
    return { key, text: JSON.stringify(v, null, 1), kind: "json" };
  });
}

/** Rebuild the payload; a blank text field that was empty before stays null. The ids, which are not shown, stay as they
 * were, except the id of something whose name was changed ("party_id" beside "party_name"). */
export function payloadFrom(
  fields: EditField[],
  original: Record<string, unknown> | null | undefined,
  label: (key: string) => string = (k) => k,
): { ok: true; value: Record<string, unknown> } | { ok: false; error: string } {
  const value: Record<string, unknown> = {};
  for (const [key, v] of Object.entries(original?.link_basis ? {} : original ?? {})) {
    const name = fields.find((f) => f.key === key.replace(/_id$/, "_name"));
    if (isIdField(key) && (!name || name.text === original?.[name.key])) value[key] = v;
  }
  for (const f of fields) {
    const t = f.text.trim();
    if (f.kind === "text") {
      value[f.key] = t === "" && (original?.[f.key] === null || original?.[f.key] === undefined) ? null : f.text;
    } else if (f.kind === "number") {
      const n = Number(t);
      if (t === "" || !Number.isFinite(n)) return { ok: false, error: `${label(f.key)} must be a number.` };
      value[f.key] = n;
    } else if (f.kind === "boolean") {
      if (t !== "true" && t !== "false") return { ok: false, error: `${label(f.key)} must be true or false.` };
      value[f.key] = t === "true";
    } else {
      try {
        value[f.key] = JSON.parse(t);
      } catch {
        return { ok: false, error: `${label(f.key)} is not valid JSON.` };
      }
    }
  }
  return { ok: true, value };
}

/** "a, b ,, c" → ["a", "b", "c"]. */
export const tagList = (text: string) =>
  text
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);
