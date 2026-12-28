import { api, apiUrl, fileUrl } from "@caseorg/api-client/api";

export type ParticipantRef = {
  kind: "group" | "party" | "person" | "custom";
  id?: number | null;
  name?: string;
  role_label?: string;
  email?: string;
  address?: string;
  member_names?: string[];
};

export function participantSummary(list?: ParticipantRef[] | null): string {
  if (!list?.length) return "";
  return list
    .map((p) => p.name || p.email || "")
    .filter(Boolean)
    .join(", ");
}

export type RecipientDirectory = {
  groups: {
    id: number;
    name: string;
    kind: string;
    role?: string;
    member_count: number;
    members: { id: number; name: string; role: string }[];
  }[];
  parties: {
    id: number;
    party_id: number;
    name: string;
    role: string;
    role_label: string;
    side: string;
    email: string;
    address: string;
  }[];
  people: {
    id: number;
    case_role_id: number;
    name: string;
    role: string;
    role_label: string;
    side: string;
    firm_name: string;
    acts_for: string[];
    email: string;
    address: string;
  }[];
};

export type LetterTemplate = {
  id: number;
  code: string;
  proceeding: string | null;
  scope: "case" | "global";
  name: string;
  audience: string;
  audience_label: string;
  target_party: { id: number; name: string; kind: string } | null;
  target_group: { id: number; name: string } | null;
  default_classification: string;
  default_classification_label: string;
  default_delivery_method: string;
  default_delivery_method_label: string;
  subject_template: string;
  body_template: string;
  notes: string;
  is_system: boolean;
  updated_at: string;
};

export type CorrespondenceVersion = {
  id: number;
  version_number: number;
  stage: "draft" | "for_signature" | "signed" | "sent_copy" | "received_copy";
  stage_label: string;
  dated_on: string | null;
  summary: string;
  is_current: boolean;
  has_body_snapshot: boolean;
  evidence:
    | { label: string; title: string; version: number; kind: string; original_name: string }
    | { restricted: true }
    | null;
  created_at: string;
};

export type CaseCorrespondenceEntry = {
  id: number;
  proceeding: string;
  channel: "letter" | "email" | "fax" | "memo" | "other";
  channel_label: string;
  direction: "outgoing" | "incoming" | "third_party";
  direction_label: string;
  subject: string;
  delivery_method: string;
  delivery_method_label: string;
  status: "draft" | "ready_for_signature" | "signed" | "sent" | "received" | "superseded";
  status_label: string;
  classification: "none" | "evidence" | "privileged" | "without_prejudice" | "confidential" | "other";
  classification_label: string;
  classification_custom_label: string;
  from_entries: ParticipantRef[];
  to_entries: ParticipantRef[];
  cc_entries: ParticipantRef[];
  correspondence_date: string | null;
  signed_on: string | null;
  sent_on: string | null;
  template_id: number | null;
  template_name: string | null;
  body_text?: string;
  /** The first sentence of a letter written here; "" for a scan. */
  first_line: string;
  notes: string;
  source_email: { label: string; title: string } | null;
  promoted_evidence: { label: string; title: string } | null;
  in_evidence: boolean;
  has_signed_version: boolean;
  version_count: number;
  versions: CorrespondenceVersion[];
  created_at: string;
  updated_at: string;
};

export type CaseCorrespondenceListResponse = {
  proceeding: string;
  counts: {
    all: number;
    letters: number;
    emails: number;
    drafts: number;
    signed: number;
    evidence: number;
    privileged: number;
    settlement: number;
  };
  items: CaseCorrespondenceEntry[];
};

export const CLASSIFICATION_OPTIONS = [
  { value: "none", label: "Organizing / none", color: "default" },
  { value: "evidence", label: "Evidence", color: "blue" },
  { value: "privileged", label: "Privileged", color: "purple" },
  { value: "without_prejudice", label: "Without prejudice / Settlement", color: "orange" },
  { value: "confidential", label: "Confidential", color: "gold" },
  { value: "other", label: "Other", color: "cyan" },
] as const;

export const STATUS_OPTIONS = [
  { value: "draft", label: "Draft" },
  { value: "ready_for_signature", label: "Ready for signature" },
  { value: "signed", label: "Signed" },
  { value: "sent", label: "Sent" },
  { value: "received", label: "Received" },
  { value: "superseded", label: "Superseded" },
] as const;

export const VERSION_STAGE_OPTIONS = [
  { value: "draft", label: "Draft" },
  { value: "for_signature", label: "Ready for signature" },
  { value: "signed", label: "Signed" },
  { value: "sent_copy", label: "Sent copy" },
  { value: "received_copy", label: "Received copy" },
] as const;

export const CHANNEL_OPTIONS = [
  { value: "letter", label: "Letter" },
  { value: "email", label: "Email" },
  { value: "fax", label: "Fax" },
  { value: "memo", label: "Memo / note" },
  { value: "other", label: "Other" },
] as const;

export const DIRECTION_OPTIONS = [
  { value: "outgoing", label: "Outgoing (from us)" },
  { value: "incoming", label: "Incoming (received)" },
  { value: "third_party", label: "Third-party / between others" },
] as const;

export const AUDIENCE_OPTIONS = [
  { value: "opposing_counsel", label: "Opposing counsel" },
  { value: "opposing_party", label: "Opposing party" },
  { value: "witness", label: "Witness" },
  { value: "expert", label: "Expert" },
  { value: "third_party", label: "Third party" },
  { value: "custodian", label: "Records custodian" },
  { value: "client", label: "Client / own side" },
  { value: "court_registry", label: "Court registry" },
  { value: "general", label: "General" },
] as const;

export const DELIVERY_OPTIONS = [
  { value: "letter", label: "Letter / mail" },
  { value: "email", label: "Email" },
  { value: "registered_mail", label: "Registered mail" },
  { value: "courier", label: "Courier" },
  { value: "fax", label: "Fax" },
  { value: "hand", label: "By hand" },
  { value: "portal", label: "Court / e-filing portal" },
  { value: "other", label: "Other" },
] as const;

export const getRecipients = (code: string) =>
  api<RecipientDirectory>(`proceedings/${encodeURIComponent(code)}/correspondence-recipients`);

export const listLetterTemplates = (code: string) =>
  api<LetterTemplate[]>(`proceedings/${encodeURIComponent(code)}/letter-templates`);

export const createLetterTemplate = (code: string, body: Record<string, unknown>) =>
  api<LetterTemplate>(`proceedings/${encodeURIComponent(code)}/letter-templates`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const updateLetterTemplate = (code: string, templateId: number, body: Record<string, unknown>) =>
  api<LetterTemplate>(`proceedings/${encodeURIComponent(code)}/letter-templates/${templateId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export const deleteLetterTemplate = (code: string, templateId: number) =>
  api<void>(`proceedings/${encodeURIComponent(code)}/letter-templates/${templateId}`, {
    method: "DELETE",
  });

export const templateDownloadUrl = (code: string, templateId: number) =>
  apiUrl(`proceedings/${encodeURIComponent(code)}/letter-templates/${templateId}/download`);

export const listCaseCorrespondence = (
  code: string,
  params: {
    view?: string;
    classification?: string;
    q?: string;
    writtenQuery?: string;
  } = {},
  signal?: AbortSignal,
) => {
  const qs = new URLSearchParams(params.writtenQuery);
  if (params.writtenQuery !== undefined) qs.set("written", "1");
  if (params.view) qs.set("view", params.view);
  if (params.classification) qs.set("classification", params.classification);
  if (params.q?.trim()) qs.set("q", params.q.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return api<CaseCorrespondenceListResponse>(`proceedings/${encodeURIComponent(code)}/case-correspondence${suffix}`, { signal });
};

export const getCaseCorrespondence = (code: string, entryId: number) =>
  api<CaseCorrespondenceEntry>(`proceedings/${encodeURIComponent(code)}/case-correspondence/${entryId}`);

export const createCaseCorrespondence = (code: string, body: Record<string, unknown>) =>
  api<CaseCorrespondenceEntry>(`proceedings/${encodeURIComponent(code)}/case-correspondence`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const updateCaseCorrespondence = (code: string, entryId: number, body: Record<string, unknown>) =>
  api<CaseCorrespondenceEntry>(`proceedings/${encodeURIComponent(code)}/case-correspondence/${entryId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export const deleteCaseCorrespondence = (code: string, entryId: number) =>
  api<void>(`proceedings/${encodeURIComponent(code)}/case-correspondence/${entryId}`, {
    method: "DELETE",
  });

export const addCorrespondenceVersion = (code: string, entryId: number, body: Record<string, unknown>) =>
  api<CaseCorrespondenceEntry>(`proceedings/${encodeURIComponent(code)}/case-correspondence/${entryId}/versions`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export async function uploadCorrespondenceVersion(
  code: string,
  entryId: number,
  file: File,
  opts: { stage?: string; dated_on?: string; summary?: string; idempotency_key?: string } = {},
): Promise<CaseCorrespondenceEntry> {
  const fd = new FormData();
  fd.append("file", file);
  if (opts.stage) fd.append("stage", opts.stage);
  if (opts.dated_on) fd.append("dated_on", opts.dated_on);
  if (opts.summary) fd.append("summary", opts.summary);
  if (opts.idempotency_key) fd.append("idempotency_key", opts.idempotency_key);
  return api<CaseCorrespondenceEntry>(
    `proceedings/${encodeURIComponent(code)}/case-correspondence/${entryId}/upload-version`,
    { method: "POST", body: fd },
  );
}

export const correspondenceDownloadUrl = (code: string, entryId: number, versionId?: number) => {
  const version = versionId == null ? "" : `/versions/${versionId}`;
  return apiUrl(`proceedings/${encodeURIComponent(code)}/case-correspondence/${entryId}${version}/download`);
};

/** An attached file belongs to a specific vault version. Only letters without a file use generated Word text. */
export function correspondenceFileUrl(code: string, entryId: number, evidence: CorrespondenceVersion["evidence"], versionId?: number) {
  if (!evidence) return correspondenceDownloadUrl(code, entryId, versionId);
  return "label" in evidence ? fileUrl(code, evidence.label, evidence.version) : null;
}

export const promoteCorrespondenceToEvidence = (code: string, entryId: number) =>
  api<CaseCorrespondenceEntry>(
    `proceedings/${encodeURIComponent(code)}/case-correspondence/${entryId}/promote-evidence`,
    { method: "POST", body: JSON.stringify({}) },
  );
