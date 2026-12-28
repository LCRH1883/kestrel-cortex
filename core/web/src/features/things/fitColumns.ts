/** Which columns of a list fit beside the item's name. Pure, for tests. */

/** The name never gets narrower than this while a column that may step aside is still shown. */
export const NAME_MIN = 240;
/** What a column without a width of its own is counted as. */
const LOOSE = 160;

/**
 * The columns to show in a list `width` pixels wide, `taken` of them used by tick boxes and ⋯. A column steps aside below
 * its own `from`; then, while the name is too narrow, the one with the largest `from` goes. One without `from` always stays.
 */
export function fitColumns<T extends { width?: number; from?: number }>(columns: T[], width: number, taken = 0): T[] {
  let shown = columns.filter((c) => !c.from || width >= c.from);
  const room = () => width - taken - shown.reduce((sum, c) => sum + (c.width ?? LOOSE), 0);
  while (room() < NAME_MIN) {
    const last = shown.reduce<T | null>((a, c) => (c.from && (!a || c.from >= a.from!) ? c : a), null);
    if (!last) break;
    shown = shown.filter((c) => c !== last);
  }
  return shown;
}
