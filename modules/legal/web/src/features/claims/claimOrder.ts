/** Claim order on the claims list: one step up or down, or drag one claim before another. Pure, for tests. */

/** The list with `id` moved one place (`step` -1 up, +1 down). Unchanged at either end. */
export function moveStep<T>(ids: T[], id: T, step: -1 | 1): T[] {
  const i = ids.indexOf(id);
  const j = i + step;
  if (i < 0 || j < 0 || j >= ids.length) return ids;
  const out = [...ids];
  [out[i], out[j]] = [out[j], out[i]];
  return out;
}

/** The list with `dragged` placed where `target` is (before it when moving up, after it when moving down). */
export function moveTo<T>(ids: T[], dragged: T, target: T): T[] {
  const from = ids.indexOf(dragged);
  const to = ids.indexOf(target);
  if (from < 0 || to < 0 || from === to) return ids;
  const out = ids.filter((x) => x !== dragged);
  out.splice(to, 0, dragged);
  return out;
}
