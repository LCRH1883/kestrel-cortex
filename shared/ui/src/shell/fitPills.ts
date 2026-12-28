/**
 * How the tabs of a side panel share its header: as many as fit, in order, and the rest under ⋯. The open one always
 * shows, taking the last place when it would not fit. `widths` are the tabs' full widths, `room` the space for them.
 */
export function fitPills(widths: readonly number[], active: number, room: number, gap = 2): number[] {
  const all = widths.map((_, i) => i);
  if (!widths.length || room <= 0) return all; // not measured yet
  const total = (list: readonly number[]) => list.reduce((sum, i) => sum + widths[i], 0) + gap * Math.max(0, list.length - 1);
  if (total(all) <= room) return all;
  const shown: number[] = [];
  for (const i of all) {
    if (total([...shown, i]) > room) break;
    shown.push(i);
  }
  if (active < 0 || shown.includes(active)) return shown.length ? shown : [Math.max(0, active)];
  while (shown.length && total([...shown, active]) > room) shown.pop();
  return [...shown, active];
}
