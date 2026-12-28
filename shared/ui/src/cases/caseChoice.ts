/** Pure helpers for CaseChoiceList, kept apart so they can be tested without a browser. */

export interface ChoiceText {
  value: string;
  text?: string;
}

/** The options a filter shows: matches on code or title, plus every chosen case so a choice never disappears. */
export function filterChoices<T extends ChoiceText>(options: T[], query: string, chosen: string[]): T[] {
  const q = query.trim().toLowerCase();
  if (!q) return options;
  return options.filter((o) => `${o.value} ${o.text ?? ""}`.toLowerCase().includes(q) || chosen.includes(o.value));
}

/** The chosen cases after ticking or unticking one; a single choice replaces the previous one. */
export function toggleChoice(chosen: string[], code: string, on: boolean, multiple: boolean): string[] {
  if (!multiple) return on ? [code] : [];
  if (on) return chosen.includes(code) ? chosen : [...chosen, code];
  return chosen.filter((v) => v !== code);
}
