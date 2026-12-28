/** Pin a locally filtered selection only when it belongs to the current server result. */
export function keepOpenRow<T>(source: T[], visible: T[], selected: (row: T) => boolean): T[] {
  if (visible === source || visible.some(selected)) return visible;
  const row = source.find(selected);
  return row ? [row, ...visible] : visible;
}
