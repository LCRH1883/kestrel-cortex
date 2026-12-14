/** The title of an amendment: "X" -> "Amended X" -> "Further Amended X" (kept from then on). Matches the server. */
export function amendedTitle(title: string): string {
  const t = title.trim();
  const low = t.toLowerCase();
  if (!t || low.startsWith("further amended ")) return t;
  if (low.startsWith("amended ")) return `Further ${t}`;
  return `Amended ${t}`;
}
