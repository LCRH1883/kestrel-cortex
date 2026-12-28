import { api } from "@caseorg/api-client/api";
import { zoneDate } from "@caseorg/ui/time/zoneTime";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { RequestRow } from "./requestWords";

export type Activity = {
  id: number;
  request_id: number | null;
  kind: string;
  label: string;
  actor: string;
  created_at: string;
  source: {
    entry_id: number;
    subject: string;
    version_number?: number;
    version_id?: number;
    email_label?: string;
    evidence_label?: string;
    evidence_version?: number;
  } | null;
};

const root = (code: string) => `proceedings/${encodeURIComponent(code)}/case-correspondence`;
const post = (url: string, values: object) => api(url, { method: "POST", body: JSON.stringify(values) });

/** What the request form gives. */
export interface RequestValues {
  subject: string;
  asked_by: "you" | "them";
  responsible_party: string;
  asked_on: string;
  deadline?: string | null;
  deadline_source?: string;
}
const requestBody = ({ deadline, deadline_source, ...values }: RequestValues) =>
  ({ ...values, deadline: deadline || null, deadline_source: deadline_source ?? "" });

/** Today in the app's zone, "2026-12-25". */
export const today = () => zoneDate(Date.now());

export const recordActivity = (code: string, entryId: number, values: object) =>
  post(`${root(code)}/${entryId}/request-activity`, values);
export const requestFromEmail = (code: string, email_label: string, values: RequestValues) =>
  post(`${root(code)}/requests/from-email`, { email_label, ...requestBody(values) });
export const changeRequest = (code: string, entryId: number, id: number, values: RequestValues) =>
  api(`${root(code)}/${entryId}/requests/${id}`, { method: "PATCH", body: JSON.stringify(requestBody(values)) });

/** Requests of every letter and email in the case that still wait for an answer. */
export const useOutstandingRequests = (code: string) => useQuery({
  queryKey: ["correspondence-requests", code],
  queryFn: () => api<RequestRow[]>(`${root(code)}/requests`),
  enabled: !!code,
});

export interface RequestHint {
  asked_by: "you" | "them";
  quote: string;
  /** False when the message is protected: its words then stay with it. */
  copy: boolean;
}
const hintsKey = (code: string) => ["correspondence-requests", code, "hints"];

/** Messages that may ask for something, by label, and who seems to ask. No words of theirs. */
export const useRequestHints = (code: string) => useQuery({
  queryKey: hintsKey(code),
  queryFn: () => api<{ on: boolean; hints: Record<string, "you" | "them">; more?: boolean }>(`${root(code)}/request-hints`),
  // A large case is read in parts, newest first: ask again until all of it has been. The limit ends it if nothing is kept.
  refetchInterval: (query) => (query.state.data?.more && !query.state.error && query.state.dataUpdateCount < 400 ? 300 : false),
  enabled: !!code,
});

/** The sentence, asked for only with its own message open. */
export const useRequestHint = (code: string, label: string, enabled: boolean) => useQuery({
  queryKey: [...hintsKey(code), label],
  queryFn: () => api<{ hint: RequestHint | null }>(`${root(code)}/request-hints/${encodeURIComponent(label)}`),
  enabled,
});
export const answerHint = (code: string, label: string, dismissed: boolean) =>
  post(`${root(code)}/request-hints/${encodeURIComponent(label)}`, { dismissed });

/** One letter's requests and everything recorded about them. */
export function useLetterRequests(code: string, entryId: number) {
  const client = useQueryClient();
  const url = `${root(code)}/${entryId}`;
  const query = useQuery({
    queryKey: ["correspondence-requests", code, entryId],
    queryFn: () => api<{ requests: RequestRow[]; activity: Activity[] }>(`${url}/requests`),
  });
  const onSuccess = () => client.invalidateQueries({ queryKey: ["correspondence-requests", code] });
  const create = useMutation({
    mutationFn: (values: RequestValues) => post(`${url}/requests`, requestBody(values)),
    onSuccess,
  });
  const record = useMutation({
    mutationFn: (values: Record<string, unknown>) => recordActivity(code, entryId, values),
    onSuccess,
  });
  const change = useMutation({
    mutationFn: ({ id, values }: { id: number; values: RequestValues }) =>
      changeRequest(code, entryId, id, values),
    onSuccess,
  });
  return { query, create, change, record, requests: query.data?.requests ?? [], activity: query.data?.activity ?? [] };
}
export type LetterRequestsData = ReturnType<typeof useLetterRequests>;
