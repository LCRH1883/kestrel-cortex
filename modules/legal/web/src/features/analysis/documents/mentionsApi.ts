import { api } from "@caseorg/api-client/api";
import type {
  MentionDecisionData,
  MentionGroup,
  MentionJob,
  MentionPageData,
  MentionStatus,
  MentionStatusFilter,
  NextMentionData,
} from "./mentionsModel";

export interface ReviewRequest {
  action: "link" | "none_of_them" | "not_person" | "create" | "date_reading" | "keep_readings" | "not_date";
  party?: number | null;
  reading?: string;
  never_match?: number[];
}

export interface ReviewResponse {
  id: number;
  status: MentionStatus;
  decision: MentionDecisionData | null;
  open: MentionDecisionData | null;
  rejected: number[];
}

export interface BulkRequest {
  ids: number[];
  action: "link" | "none_of_them";
  party: number;
}

export interface BulkResponse {
  decided: number;
  next: number | null;
}

export interface WithdrawResponse {
  person: number;
  rejected: boolean;
  withdrawn: number;
}

interface EmailParticipant {
  header: "from" | "sender" | "to" | "cc" | "bcc";
  address: string;
  person: { id: number; name: string };
}

export interface IdentifierPage {
  block: { label: string; version: number; page: number | null; block_key: string; order: number } | null;
  candidates: { kind: "email" | "phone" | "invoice" | "address" | "amount"; written: string; start: number; end: number;
    snippet: { before: string; text: string; after: string } }[];
  refused: "" | "too_long" | "not_nfc" | "too_many" | "no_locator";
  next: number | null;
  participants: { matches: EmailParticipant[]; limited: boolean } | null;
}

const jobsPath = (code: string) => `proceedings/${encodeURIComponent(code)}/intelligence/jobs`;
const jobPath = (code: string, id: string) => `${jobsPath(code)}/${encodeURIComponent(id)}`;
const post = (data: unknown) => ({ method: "POST", body: JSON.stringify(data) });

export const mentionsApi = {
  job: (code: string, id: string) => api<MentionJob>(jobPath(code, id)),

  control: (code: string, id: string, action: "cancel" | "retry") =>
    api<MentionJob>(`${jobPath(code, id)}/${action}`, post({})),

  groups: (code: string, id: string) =>
    api<{ groups: MentionGroup[] }>(`${jobPath(code, id)}/mentions/groups`),

  page: (
    code: string,
    id: string,
    filters: { group?: string; status: MentionStatusFilter; source?: string; cursor?: string },
  ) => {
    const qs = new URLSearchParams({ status: filters.status });
    if (filters.group) qs.set("group", filters.group);
    if (filters.source) qs.set("source", filters.source);
    if (filters.cursor && filters.cursor !== "0") qs.set("cursor", filters.cursor);
    return api<MentionPageData>(`${jobPath(code, id)}/mentions?${qs}`);
  },

  next: (code: string, id: string, opts: { after?: number; group?: string; source?: string }) => {
    const qs = new URLSearchParams();
    if (opts.after) qs.set("after", String(opts.after));
    if (opts.group) qs.set("group", opts.group);
    if (opts.source) qs.set("source", opts.source);
    const suffix = qs.size ? `?${qs}` : "";
    return api<NextMentionData | null>(`${jobPath(code, id)}/mentions/next${suffix}`);
  },

  identifiers: (code: string, id: string, source: number, after: number) =>
    api<IdentifierPage>(`${jobPath(code, id)}/mentions/identifiers?${new URLSearchParams({
      source: String(source), after: String(after),
    })}`),

  review: (code: string, id: string, mentionId: number, body: ReviewRequest) =>
    api<ReviewResponse>(`${jobPath(code, id)}/mentions/${mentionId}/review`, post(body)),

  bulk: (code: string, id: string, body: BulkRequest) =>
    api<BulkResponse>(`${jobPath(code, id)}/mentions/bulk`, post(body)),

  withdraw: (code: string, id: string, row: number, party: number) =>
    api<WithdrawResponse>(`${jobPath(code, id)}/name-rejections/withdraw`, post({ row, party })),
};
