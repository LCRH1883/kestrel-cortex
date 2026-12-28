/** Case details that can be filled from text selected in a pleading. */
export const CASE_DETAIL_FIELDS = [
  { field: "title", label: "Case title (style of cause)", max: 300 },
  { field: "court_file_number", label: "Court file number", max: 60 },
  { field: "court", label: "Court", max: 120 },
  { field: "registry", label: "Registry", max: 60 },
  { field: "label", label: "Short name of the case", max: 200 },
] as const;

export type CaseDetailField = (typeof CASE_DETAIL_FIELDS)[number]["field"];

/** Selected text as one line: line breaks and runs of spaces from the page become single spaces. */
export function oneLine(text: string): string {
  return text.replace(/\s+/gu, " ").trim();
}

/** The value to save: one line, and a court file number without the "No." or "Court File No." printed before it. */
export function detailValue(field: CaseDetailField, selected: string): string {
  const value = oneLine(selected);
  if (field !== "court_file_number") return value;
  return value.replace(/^(?:court\s+)?(?:file\s+)?(?:no|number)[.:\s]+(?=[^.:\s])/iu, "");
}

/** Why the selection can't be used for the field, or null when it can. */
export function detailProblem(field: CaseDetailField, value: string): string | null {
  const spec = CASE_DETAIL_FIELDS.find((f) => f.field === field)!;
  if (!value) return "Select some text first.";
  const length = Array.from(value).length;
  if (length > spec.max) return `${spec.label} can be at most ${spec.max} characters; the selection has ${length}.`;
  return null;
}
