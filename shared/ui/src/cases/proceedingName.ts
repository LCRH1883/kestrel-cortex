import type { Proceeding } from "@caseorg/api-client/api";

type Named = Pick<Proceeding, "code" | "label" | "title" | "court_file_number">;

/** The case's own name: the label, else the title, else the code. */
export function proceedingName(p: Named): string {
  return p.label || p.title || p.code;
}

/** One line for pickers and headers, e.g. "Acme dispute · S-258101" or "Acme dispute · Not filed". */
export function proceedingLine(p: Named): string {
  return `${proceedingName(p)} · ${p.court_file_number || "Not filed"}`;
}

/** The parts of a case the short name is built from. */
type WithParties = Named & { parties?: Pick<Proceeding["parties"][number], "short_name" | "name" | "side" | "order">[] };

/** A name short enough for the sidebar: the label, else "Lee v. Northgate" from the parties, else the full name. */
export function proceedingShort(p: WithParties): string {
  if (p.label) return p.label;
  const title = p.title || p.code;
  const sides = title.split(/\s+v\.?\s+/i);
  if (sides.length !== 2 || !p.parties?.length) return title;
  const short = sides.map((side) => {
    const lead = p.parties!.find((x) => x.short_name && side.toLowerCase().includes(x.name.toLowerCase()));
    return lead?.short_name || side;
  });
  return short.join(" v. ");
}

/** One or two letters for the case's square: "Lee v. Northgate" → "LN", "Acme dispute" → "AD". */
export function caseLetters(name: string): string {
  const sides = name.split(/\s+v\.?\s+/i).map((s) => s.trim()).filter(Boolean);
  const words = sides.length > 1 ? sides : name.split(/\s+/).filter((w) => /[\p{L}\p{N}]/u.test(w));
  return words.slice(0, 2).map((w) => w.match(/[\p{L}\p{N}]/u)?.[0] ?? "").join("").toUpperCase() || "?";
}
