// Case suggestions for chats still in the Evidence Inbox. Mirrors chats/api_case_suggest.py.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import type { AssignResponse } from "../../inbox/types";

export type Strength = "strong" | "weak";

export interface SuggestionReason {
  basis: "phone" | "account" | "name" | "party_sender" | "party_title";
  strength: Strength;
  text: string;
  evidence: string[];
}

export interface CaseSuggestion {
  proceeding: string;
  proceeding_label: string;
  proceeding_status: string;
  score: number;
  strength: Strength;
  reasons: SuggestionReason[];
}

export interface ScriptShare {
  script: "hangul" | "latin" | "other";
  label: string;
  letters: number;
  share: number;
}

export interface InboxChat {
  acquisition_id: number;
  label: string;
  title: string;
  original_filename: string;
  received_from: string;
  platform: string;
  platform_label: string;
  status: string;
  status_label: string;
  message_count: number;
  suggested_title: { title: string; basis: "export" | "senders" | "current"; basis_label: string };
  languages: ScriptShare[];
  produced_by: { value: "owner" | "unknown"; label: string; detail: string };
  suggestions: CaseSuggestion[];
}

export interface FileResponse extends AssignResponse {
  title: string;
  label?: string;
}

const KEY = "chat-inbox-suggestions";

/** The suggestions for one Inbox chat copy (undefined while loading, null when it is not an Inbox chat). */
export function useCaseSuggestions(acquisitionId: number, pending: boolean) {
  return useQuery({
    queryKey: [KEY, acquisitionId],
    queryFn: async () => {
      const out = await api<{ results: InboxChat[] }>(`chats/inbox-suggestions?acquisition=${acquisitionId}`);
      return out.results[0] ?? null;
    },
    // Senders and languages only exist once the chat has been read.
    refetchInterval: pending ? 3000 : false,
  });
}

interface FileBody {
  proceeding: string;
  title: string;
}

const post = (id: number, body: FileBody, dryRun: boolean) =>
  api<FileResponse>(`chats/inbox-suggestions/${id}/file${dryRun ? "?dry_run=1" : ""}`, {
    method: "POST",
    body: JSON.stringify(body),
  });

/** What filing would do, with its warnings. Changes nothing. */
export function usePreviewFiling(acquisitionId: number) {
  return useMutation({ mutationFn: (body: FileBody) => post(acquisitionId, body, true) });
}

/** File the chat into a case (the same approved grant and review decision as the Inbox's own assign). */
export function useFileChat(acquisitionId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: FileBody) => post(acquisitionId, body, false),
    onSuccess: (out) => {
      for (const key of [[KEY], ["inbox"], ["evidence"], ["item-review"], ["chats", out.proceeding]])
        client.invalidateQueries({ queryKey: key });
    },
  });
}

export const percent = (share: number) => (share > 0 && share < 0.01 ? "under 1%" : `${Math.round(share * 100)}%`);
