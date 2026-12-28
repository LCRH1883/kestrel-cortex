import type { GridColumnDef } from "@caseorg/ui/lists/gridColumns";

/** Starting widths that fit the room there is: columns in `aside` step aside in order until the rest fits, and `wide`
 * takes what is left. Columns or widths the user chose still win (they are kept in the saved layout). */
export function fitColumns(defs: GridColumnDef[], room: number, wide: string, aside: string[]): GridColumnDef[] {
  if (!room) return defs;
  const out = new Set(defs.filter((d) => d.defaultVisible === false).map((d) => d.key));
  const least = defs.find((d) => d.key === wide)?.minWidth ?? 120;
  const others = () => defs.reduce((sum, d) => (d.key === wide || out.has(d.key) ? sum : sum + d.defaultWidth), 0);
  for (const key of aside) {
    if (others() + least <= room) break;
    out.add(key);
  }
  return defs.map((d) => d.key === wide
    ? { ...d, defaultWidth: Math.max(least, room - others()) }
    : { ...d, defaultVisible: !out.has(d.key) });
}
