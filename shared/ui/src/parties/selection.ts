export const PARTY_SIDE_NAMES: Readonly<Record<string, string>> = {
  plaintiff: "Plaintiffs",
  defendant: "Defendants",
  plaintiff_cc: "Plaintiffs by counterclaim",
  defendant_cc: "Defendants by counterclaim",
};

export function partyGroupLabel(group: { name: string; kind?: string; role?: string }) {
  if (group.kind !== "role") return group.name;
  const name = PARTY_SIDE_NAMES[group.role ?? ""] ?? group.name;
  return /^all\s/i.test(name) ? name : `All ${name.charAt(0).toLowerCase()}${name.slice(1)}`;
}

export function mergePartyIds(current: number[], added: number[]): number[] {
  return [...new Set([...current, ...added])];
}
