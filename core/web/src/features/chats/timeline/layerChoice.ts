// The translation layer shown in each column of the side-by-side timeline, kept in the URL as
// ?tl=<label>:<layer>,<label>:<layer>. It is keyed by the chat's label, not its position, so it survives adding,
// removing and reordering columns. No imports: tested with node --test.

/** Chat label → the id of the layer shown under its messages. A chat without an entry shows no translation. */
export type LayerChoice = Record<string, number>;

/** Reads ?tl=. Entries for chats that are not columns, repeated chats and anything that is not a layer id are dropped. */
export function parseLayerChoice(raw: string | null | undefined, sources: string[]): LayerChoice {
  const out: LayerChoice = {};
  for (const part of (raw ?? "").split(",")) {
    const at = part.lastIndexOf(":");
    if (at <= 0) continue;
    const label = part.slice(0, at).trim();
    const id = part.slice(at + 1).trim();
    if (!/^[1-9]\d{0,11}$/.test(id) || !sources.includes(label) || label in out) continue;
    out[label] = Number(id);
  }
  return out;
}

/** Writes ?tl= in column order; "" when no column shows a translation (the parameter is then left out). */
export function formatLayerChoice(choice: LayerChoice, sources: string[]): string {
  return sources.filter((label) => choice[label]).map((label) => `${label}:${choice[label]}`).join(",");
}

/** The timeline API's `layers`: one layer id per column in column order, empty for none ("12,,7"); "" when none at all. */
export function layersParam(choice: LayerChoice, sources: string[]): string {
  const ids = sources.map((label) => (choice[label] ? String(choice[label]) : ""));
  return ids.some(Boolean) ? ids.join(",") : "";
}

/** The choice with one chat's layer set, or cleared with null. */
export function withLayer(choice: LayerChoice, label: string, layer: number | null): LayerChoice {
  const next = { ...choice };
  if (layer) next[label] = layer;
  else delete next[label];
  return next;
}

/** What a translated text carries wherever it is shown or copied. */
export interface TranslationWords {
  text: string;
  status: string;
  status_label: string;
  /** How this text was made: "Local AI", "Imported file", "Typed by hand". */
  method_label: string;
  /** "imported from <file> (<evidence label and version>)" for an imported text, else "". */
  note?: string;
}

/** The label in words, never colour alone: "Translation · Local AI · To review". */
export const translationWords = (t: Pick<TranslationWords, "method_label" | "status_label">) =>
  `Translation · ${t.method_label} · ${t.status_label}`;

/**
 * The line a copied or exported message gets after its original when a translation is shown with it:
 * "    [translation · Local AI · To review] <text>". A rejected translation is not shown, so it is not copied either.
 */
export function translationLine(t: TranslationWords | null | undefined): string | null {
  if (!t || t.status === "rejected" || !t.text) return null;
  const how = [t.method_label, t.status_label, t.note].filter(Boolean).join(" · ");
  return `    [translation · ${how}] ${t.text.replace(/\n/g, "\n    ")}`;
}

/** A message's copied line, followed by its translation line when it has one. */
export function withTranslationLine(line: string, t: TranslationWords | null | undefined): string {
  const extra = translationLine(t);
  return extra ? `${line}\n${extra}` : line;
}
