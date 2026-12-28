// Private imports as columns of the side-by-side timeline (the server reads them as "review:<id>").
import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import { chatsUrl } from "@caseorg/ui/links/urls";
import type { ChatSourceSummary } from "./types";

export type ImportSummary = { id: number; name: string; count: number; first_day?: string; last_day?: string };

const PREFIX = "review:";
export const reviewsPath = (code: string) => `proceedings/${code}/chats/reviews`;
export const privateLabel = (id: number) => `${PREFIX}${id}`;
export const isPrivateLabel = (label: string) => label.startsWith(PREFIX);
export const reviewIdOf = (label: string) => (isPrivateLabel(label) ? Number(label.slice(PREFIX.length)) || null : null);
/** One message of a private import, opened in its own view. */
export const reviewMessageUrl = (code: string, id: number, seq?: number) =>
  chatsUrl(code) + `?review=${id}` + (seq != null ? `&msg=${seq}` : "");

export function importName(name: string) {
  return name.replace(/\.(txt|zip|json|xml|csv)$/i, "") || name;
}

/** Your private imports in this case, newest first (same query as the Chats list). */
export function useReviewImports(code: string) {
  return useQuery({ queryKey: [reviewsPath(code)], queryFn: () => api<ImportSummary[]>(reviewsPath(code)) });
}

/** Private imports shaped like filed chats, for the side-by-side chat picker. */
export function importsAsSources(imports: ImportSummary[] | undefined): ChatSourceSummary[] {
  return (imports ?? []).map((i) => ({
    label: privateLabel(i.id), version: 0, title: importName(i.name), platform: "other" as ChatSourceSummary["platform"],
    platform_label: "Private import", status: "ready", status_label: "Ready", message_count: i.count,
    coverage_start: i.first_day ?? null, coverage_end: i.last_day ?? null, timezone: "", timezone_confirmed: true,
    warnings: 0,
  }));
}
