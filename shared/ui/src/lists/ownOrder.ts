/** A person's own order for a list ("My own order"): the rows they placed first, then the rest as they came.
 * Pure, so it is unit tested. The server keeps the order in a saved view (core documents/view_order.py). */

/** As many rows as the server keeps (view_order.MAX_ORDER). */
export const MAX_ORDER = 2000;

export type Place<K> = "top" | "up" | "down" | "bottom" | { before: K } | { after: K };

export function inOwnOrder<T, K>(rows: T[], order: readonly K[], keyOf: (row: T) => K): T[] {
  const place = new Map(order.map((key, i) => [key, i]));
  const rank = (row: T) => place.get(keyOf(row)) ?? order.length;
  // Array.sort is stable, so rows without a place keep the list's own order.
  return [...rows].sort((a, b) => rank(a) - rank(b));
}

/** The order after moving `keys` together. `shown` is what the list shows now, top to bottom: "up", "down", "top"
 * and "bottom" are about those rows, so a move under a filter goes where it looks like it goes. Rows the filter hides
 * keep their places. */
export function placeRows<K>(order: readonly K[], shown: readonly K[], keys: readonly K[], to: Place<K>): K[] {
  const placed = new Set(order);
  const full = [...order, ...shown.filter((k) => !placed.has(k))];
  const wanted = new Set(keys);
  const moving = full.filter((k) => wanted.has(k));
  const rest = full.filter((k) => !wanted.has(k));
  const others = shown.filter((k) => !wanted.has(k));
  if (!moving.length || !others.length) return full.slice(0, MAX_ORDER);
  const first = shown.findIndex((k) => wanted.has(k));
  let last = -1;
  shown.forEach((k, i) => { if (wanted.has(k)) last = i; });
  let target: K | undefined;
  let after = false;
  if (to === "top") target = others[0];
  else if (to === "bottom") [target, after] = [others[others.length - 1], true];
  else if (to === "up") target = shown[first - 1] ?? others[0];
  else if (to === "down") [target, after] = [shown.slice(last + 1).find((k) => !wanted.has(k)) ?? others[others.length - 1], true];
  else if ("before" in to) target = to.before;
  else [target, after] = [to.after, true];
  const at = rest.indexOf(target as K);
  if (at < 0) return full.slice(0, MAX_ORDER);
  rest.splice(after ? at + 1 : at, 0, ...moving);
  return rest.slice(0, MAX_ORDER);
}
