import type { QueryClient } from "@tanstack/react-query";

export const evidenceAccessKey = (code: string) => ["evidence-access", code] as const;

/** A linked file can feed many chats, comparisons, exhibits and searches. Drop cached data before refetching.
 * A grant is case-specific. Trash and global restrictions can affect every case on this client. */
export function resetChatAccess(client: QueryClient, code?: string) {
  // The evidence panel that requested removal is still mounted. Its owner refreshes it after navigation.
  client.removeQueries({
    type: "inactive",
    predicate: ({ queryKey: [area, proceeding, item, part] }) =>
      area === "evidence" && (code == null || proceeding === code) &&
      (item === "chat-exhibit-copies" || part === "chat-exhibits"),
  });
  client.setQueriesData<number>({
    queryKey: code == null ? ["evidence-access"] : evidenceAccessKey(code),
  }, (version) => (version ?? 0) + 1);
  return client.resetQueries({
    predicate: ({ queryKey: [area, proceeding], meta }) =>
      (code == null || proceeding === code) &&
      (area === "chats" || area === "search" || meta?.dependsOnEvidenceAccess === true),
  });
}

/** File matches and court marks belong to the source across cases. They also affect exhibit
 * warnings, comparisons, linked transcripts, and whether a message can go into a court copy. */
export function refreshChatEvidence(client: QueryClient, label: string) {
  return client.invalidateQueries({
    predicate: ({ queryKey: [area, , source] }) =>
      area === "evidence" || area === "search" || (area === "chats" &&
        (source === label || source === "compare" || source === "comparisons" || source === "timeline")),
  });
}

/** A reviewed transcript also changes translation eligibility, search results and side-by-side rows. */
export function refreshChatText(client: QueryClient, code: string, label: string) {
  return client.invalidateQueries({
    predicate: ({ queryKey: [area, proceeding, source, part] }) =>
      proceeding === code && (area === "search" || (area === "chats" &&
        (source === "timeline" || (source === label &&
          (part === "translations" || part === "transcripts" || part === "transcript-search"))))),
  });
}
