/** Each request also returns ordinary notes. Fetch them even without evidence uses, and merge by passage. */
export async function loadAnnotations<T extends { anchor_id: number }>(
  ids: string,
  fetchBatch: (anchors: string) => Promise<T[]>,
): Promise<T[]> {
  const all = ids.split(",");
  const merged = new Map<number, T>();
  for (let start = 0; start < all.length; start += 500) {
    const rows = await fetchBatch(all.slice(start, start + 500).join(","));
    for (const row of rows) merged.set(row.anchor_id, row);
  }
  return Array.from(merged.values());
}
