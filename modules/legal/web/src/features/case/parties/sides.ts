import type { ClaimSide, Joinder } from "@caseorg/api-client/api";

export const JOINDER_OPTIONS: { value: Joinder; label: string }[] = [
  { value: "not_stated", label: "Not stated" },
  { value: "joint", label: "Jointly" },
  { value: "several", label: "Severally" },
  { value: "joint_several", label: "Jointly and severally" },
  { value: "alternative", label: "In the alternative" },
];

/** "the Defendants, Beta Corp." — chosen groups by name, then parties chosen on their own. */
export function sideSummary(side: ClaimSide | undefined): string {
  if (!side) return "";
  const groups = new Map<number, string>();
  const people: string[] = [];
  for (const c of side.covered) {
    if (c.via_group) groups.set(c.via_group.id, c.via_group.name);
    else people.push(c.short_name || c.name);
  }
  return [...groups.values(), ...people].join(", ");
}
