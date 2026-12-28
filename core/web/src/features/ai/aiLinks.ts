/**
 * Where the old AI screen's addresses (/c/:code/ai?tab=…) lead now that AI works in context: agent runs have their
 * own screen, proposals and passages are decided in Inbox → AI suggestions, and questions are asked in the AI view
 * (from the case's Home).
 */
export const agentRunsUrl = (code: string, at: { run?: string | null; prompt?: string | null } = {}) => {
  const q = new URLSearchParams();
  if (at.run) q.set("run", at.run);
  if (at.prompt) q.set("prompt", at.prompt);
  const s = q.toString();
  return `/c/${encodeURIComponent(code)}/agents${s ? `?${s}` : ""}`;
};

export function oldAiUrl(code: string, params: URLSearchParams): string {
  const c = encodeURIComponent(code);
  const tab = params.get("tab");
  if (tab === "runs") return agentRunsUrl(code, { run: params.get("run"), prompt: params.get("prompt") });
  if (tab === "proposals") return `/c/${c}/suggestions?from=proposal`;
  if (tab === "review") {
    const snippet = Number(params.get("snippet"));
    return snippet ? `/c/${c}/suggestions?show=all&sel=snippet:${snippet}` : `/c/${c}/suggestions?from=snippet`;
  }
  return `/c/${c}`;
}
