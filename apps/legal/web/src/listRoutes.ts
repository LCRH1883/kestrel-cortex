// Persist only display filters. Record selections, pages, import commands and links are transient.
const paramsByScreen: Record<string, string[]> = {
  "court-timeline": ["court_party", "court_party_group"],
  documents: ["party", "party_group"],
  chronology: ["court_party", "court_party_group", "order", "view", "party", "party_group", "mode", "compare", "claim"],
  legislation: ["jur", "kind", "q", "sj"],
  "analysis/timeline": ["lens", "claim", "incident", "party", "compare", "mode", "dimension", "from", "to", "show"],
  "analysis/compare": ["lane", "from", "to"],
  "analysis/documents": ["status", "source"],
  "analysis/suggestions": ["status", "kind", "origin"],
  "analysis/gaps": ["type", "state", "claim"],
  "analysis/exports": ["kind"],
  evidence: ["q", "flag", "kind", "processing", "linked", "tag", "relevance", "sort", "view", "reading", "undated", "upload"],
  notes: ["q", "view", "linked"],
  people: ["case", "q", "role", "side", "kind"],
  authorities: ["q", "scope"],
  search: ["q", "kinds", "mode", "notes"],
  "correspondence/inbox": ["mail_account", "mail_folder", "sort", "table_search"],
};

export function listRoute(pathname: string) {
  const parts = pathname.split("/").filter(Boolean);
  const inCase = parts[0] === "c" && !!parts[1];
  const area = inCase ? parts.slice(2) : parts;
  const screen = !inCase || area[0] === "analysis" ? area.slice(0, 2).join("/") : area[0] ?? "documents";
  const scope = JSON.stringify([inCase ? parts[1] : null, screen]);
  const base = area.length <= screen.split("/").length;
  const pick = (search: string) => {
    const params = new URLSearchParams(search);
    const filters = new URLSearchParams();
    for (const key of Object.hasOwn(paramsByScreen, screen) ? paramsByScreen[screen] : []) {
      if (inCase && screen === "people" && key === "case") continue;
      for (const value of params.getAll(key)) filters.append(key, value);
    }
    return filters.toString();
  };
  return { scope, base, pick };
}
