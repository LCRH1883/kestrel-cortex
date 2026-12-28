import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import { listReviewQueue } from "../register/api";
import { suggestionsKey, suggestionsWaiting } from "./suggestionsApi";

const count = (query: string) => () => api<{ total: number }>(`inbox?${query}&count_only=1`).then((r) => r.total);

/**
 * How many items wait, for the counts beside Inbox → Files, Mail and AI suggestions, and Court case → Document checks
 * in the sidebar (keys are the screens' ids in navPlaces):
 * - Files: files still to sort (To sort or Started), in any case or none; emails and letters count under Mail.
 * - Mail: emails and letters in no case yet.
 * - AI suggestions: suggestions for the open case waiting for a decision.
 * - Document checks: the open case's checks still open.
 * Query keys start with "inbox" / "inbox-suggestions", so the decisions that change them refresh them too.
 */
export function useInboxCounts(code: string | undefined): Partial<Record<string, number>> {
  const opts = { staleTime: 30_000, refetchInterval: 120_000 };
  const files = useQuery({ queryKey: ["inbox", "count", "to-sort"], queryFn: count("status=unreviewed,in_review&files=1"), ...opts });
  const mail = useQuery({ queryKey: ["inbox", "count", "mail-to-file"], queryFn: count("correspondence=1&no_case=1"), ...opts });
  const ai = useQuery({
    queryKey: [...suggestionsKey(code ?? ""), "count"],
    queryFn: () => suggestionsWaiting(code!),
    enabled: !!code,
    ...opts,
  });
  // "review-queue" + code: resolving a check (ReviewQueuePanel) refreshes this count too.
  const checks = useQuery({
    queryKey: ["review-queue", code ?? "", "count"],
    queryFn: () => listReviewQueue(code!, { status: "open" }).then((r) => r.counts.open),
    enabled: !!code,
    ...opts,
  });
  return {
    "inbox-files": files.data,
    "inbox-mail": mail.data,
    "inbox-ai": code ? ai.data : undefined,
    "court-checks": code ? checks.data : undefined,
  };
}
