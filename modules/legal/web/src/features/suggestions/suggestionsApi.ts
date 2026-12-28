import { api } from "@caseorg/api-client/api";

export const suggestionsKey = (code: string) => ["inbox-suggestions", code] as const;

/** How many AI suggestions wait in a case, for counts beside the Inbox and on Home. */
export const suggestionsWaiting = (code: string) =>
  api<{ suggested: number }>(`proceedings/${encodeURIComponent(code)}/inbox/suggestions?count_only=1`).then((r) => r.suggested);
