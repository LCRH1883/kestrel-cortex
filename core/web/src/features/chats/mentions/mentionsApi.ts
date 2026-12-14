import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import { chatKeys } from "../api";

export type MentionStatus = "candidate" | "confirmed" | "rejected";

/** One place in a message where a recorded name of a person of the case appears. */
export interface Mention {
  id: number;
  label: string;
  version: number;
  generation: number | null;
  chat: string;
  platform: string;
  seq: number;
  /** False when the message is no longer in the chat's current reading. */
  current: boolean;
  raw_name: string;
  status: MentionStatus;
  status_label: string;
  method: string;
  method_label: string;
  possible: number[];
  sent_local?: string;
  sender?: string;
  text?: { before: string; name: string; after: string } | null;
}

export interface MentionGroup {
  key: string;
  /** person: found for that person; several: a recorded name of more than one person; new: not recorded yet. */
  kind: "person" | "several" | "new";
  party: { id: number; name: string } | null;
  /** For a new name: its compared form, how it is mostly written and what the AI said about who it is. */
  term: string;
  name?: string;
  note?: string;
  counts: Record<MentionStatus, number>;
  total: number;
  mentions: Mention[];
}

export interface MentionList {
  groups: MentionGroup[];
  parties: { id: number; name: string; role: string }[];
  /** Whether a new name can be added as a person of the case here. */
  can_add_person: boolean;
  statuses: { value: MentionStatus; label: string }[];
}

export interface ScanResult {
  chats: number;
  names: number;
  found: number;
  new: number;
}

const url = (code: string) => `proceedings/${code}/chats/mentions`;
const key = (code: string) => [...chatKeys.all(code), "mentions"] as const;

export function useMentions(code: string, status: MentionStatus | "") {
  return useQuery({
    queryKey: [...key(code), status],
    queryFn: () => api<MentionList>(`${url(code)}${status ? `?status=${status}` : ""}`),
  });
}

export function useScanMentions(code: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => api<ScanResult>(`${url(code)}/scan`, { method: "POST" }),
    onSuccess: () => client.invalidateQueries({ queryKey: key(code) }),
  });
}

export function useDecideMentions(code: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { ids: number[]; status: MentionStatus; party?: number | null }) =>
      api<{ decided: number }>(`${url(code)}/decide`, { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => client.invalidateQueries({ queryKey: key(code) }),
  });
}

export type NameAction = "person" | "alias" | "reject";

/** Decide a new name everywhere it was proposed: a new person of the case, an alias of one, or rejected. */
export function useResolveName(code: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { term: string; action: NameAction; party?: number | null }) =>
      api<{ decided: number; party?: number; recorded?: string }>(`${url(code)}/name`, {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: chatKeys.all(code) }),
  });
}

/** Refresh the list of names (after an AI answer added some). */
export function useRefreshMentions(code: string) {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: key(code) });
}

/** What an AI question about names found, as the run log keeps it. */
export interface NameProposal {
  names: { name: string; seq: number; term: string; note: string }[];
  added: number;
  already_recorded: number;
  already_rejected: number;
  from_seq: number;
  to_seq: number;
  last_message: number;
}
