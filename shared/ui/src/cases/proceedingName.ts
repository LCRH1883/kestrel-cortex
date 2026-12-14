import type { Proceeding } from "@caseorg/api-client/api";

type Named = Pick<Proceeding, "code" | "label" | "title" | "court_file_number">;

/** The case's own name: the label, else the title, else the code. */
export function proceedingName(p: Named): string {
  return p.label || p.title || p.code;
}

/** One line for pickers and headers, e.g. "Acme dispute · S-000001" or "Acme dispute · Not filed". */
export function proceedingLine(p: Named): string {
  return `${proceedingName(p)} · ${p.court_file_number || "Not filed"}`;
}
