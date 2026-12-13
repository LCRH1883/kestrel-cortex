/** Keep the screen when switching cases. Record identifiers belong to the original case. */
export function proceedingDestination(code: string, pathname: string, search: string): string {
  const base = `/c/${encodeURIComponent(code)}`;
  const [, root, , section, tab] = pathname.split("/");
  if (root !== "c" || !section) return base;
  if (section === "search") {
    const params = new URLSearchParams(search);
    params.delete("page");
    return `${base}/search${params.size ? `?${params}` : ""}`;
  }
  if (section === "read") return `${base}/evidence`;
  if (section === "letters") return `${base}/correspondence`;
  if (section === "analysis" && tab) return `${base}/analysis/${tab}`;
  if (section === "chats" && (tab === "timeline" || tab === "compare")) return `${base}/chats/${tab}`;
  return `${base}/${section}`;
}
