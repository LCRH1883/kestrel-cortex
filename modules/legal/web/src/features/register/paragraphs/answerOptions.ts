export const STANCES = [
  { value: "admits", label: "Admits" },
  { value: "denies", label: "Denies" },
  { value: "partly", label: "Admits in part / qualified" },
  { value: "no_knowledge", label: "Outside knowledge" },
  { value: "consents", label: "Consents (relief)" },
  { value: "opposes", label: "Opposes (relief)" },
  { value: "no_position", label: "No position (relief)" },
];

export const BASIS_KINDS = [
  { value: "express", label: "Party expressly said" },
  { value: "deemed_rule", label: "Rule-based position reviewed" },
  { value: "unreviewed", label: "Matching not reviewed" },
  { value: "not_located", label: "Response not located" },
];

/** An answer in the words of the form, e.g. "Denies". */
export function stanceLabel(stance?: string): string {
  return STANCES.find((s) => s.value === stance)?.label ?? stance ?? "";
}
