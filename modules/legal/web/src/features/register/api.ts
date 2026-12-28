import { api } from "@caseorg/api-client/api";
import { appendPartyFilters, type PartySelection } from "@caseorg/ui/parties/api";
import type { HistoryWhere, PleadingHistory } from "./historyTypes";
import type {
  ConfirmParagraphComparisonPayload,
  ConfirmParagraphComparisonResponse,
  CourtTimelineResponse,
  CreateDocumentTypePayload,
  DocumentFamilyAsOfResponse,
  DocumentFamilyBranch,
  DocumentTypeItem,
  DocumentTypeOption,
  ParagraphComparisonResponse,
  ParagraphEditPreview,
  ParagraphEditResponse,
  RegisterAsOfResponse,
  RegisterFamilyDetail,
  RegisterListResponse,
  RelinkChoice,
  RelinkOptions,
  ReviewQueueCategory,
  ReviewQueueItem,
  ReviewQueueResponse,
  ReviewQueueStatus,
  SuggestMatchesResponse,
  VersionParagraphsResponse,
} from "./types";

export const listDocumentTypes = (q = "") =>
  api<DocumentTypeOption[]>(`document-types${q ? `?q=${encodeURIComponent(q)}` : ""}`);

export const createDocumentType = (body: CreateDocumentTypePayload) =>
  api<DocumentTypeItem>("document-types", {
    method: "POST",
    body: JSON.stringify(body),
  });

export function listRegister(
  code: string,
  params: {
    shortcut?: string;
    homeClass?: number | null;
    partyId?: number | null;
    partyGroupId?: number | null;
    parties?: PartySelection;
    q?: string;
    showHistory?: boolean;
    asOf?: string | null;
  } = {},
) {
  const qs = new URLSearchParams();
  if (params.shortcut && params.shortcut !== "all") qs.set("shortcut", params.shortcut);
  if (params.homeClass) qs.set("class", String(params.homeClass));
  if (params.partyId) qs.set("party", String(params.partyId));
  if (params.partyGroupId) qs.set("party_group", String(params.partyGroupId));
  appendPartyFilters(qs, params.parties);
  if (params.q?.trim()) qs.set("q", params.q.trim());
  if (params.showHistory) qs.set("show_history", "1");
  if (params.asOf?.trim()) qs.set("as_of", params.asOf.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return api<RegisterListResponse>(`proceedings/${encodeURIComponent(code)}/documents${suffix}`);
}

export const getRegisterFamily = (code: string, familyId: number) =>
  api<RegisterFamilyDetail>(`proceedings/${encodeURIComponent(code)}/documents/${familyId}`);

export const createRegisterFamily = (code: string, body: Record<string, unknown>) =>
  api<RegisterFamilyDetail>(`proceedings/${encodeURIComponent(code)}/documents`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const updateRegisterFamily = (code: string, familyId: number, body: Record<string, unknown>) =>
  api<RegisterFamilyDetail>(`proceedings/${encodeURIComponent(code)}/documents/${familyId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export const addRegisterVersion = (code: string, familyId: number, body: Record<string, unknown>) =>
  api<RegisterFamilyDetail>(`proceedings/${encodeURIComponent(code)}/documents/${familyId}/versions`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const recordRegisterEvent = (code: string, familyId: number, body: Record<string, unknown>) =>
  api<RegisterFamilyDetail>(`proceedings/${encodeURIComponent(code)}/documents/${familyId}/events`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const updateRegisterVersion = (code: string, familyId: number, versionId: number, body: Record<string, unknown>) =>
  api<RegisterFamilyDetail>(`proceedings/${encodeURIComponent(code)}/documents/${familyId}/versions/${versionId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export const updateRegisterEvent = (code: string, familyId: number, eventId: number, body: Record<string, unknown>) =>
  api<RegisterFamilyDetail>(`proceedings/${encodeURIComponent(code)}/documents/${familyId}/events/${eventId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export const deleteRegisterEvent = (code: string, familyId: number, eventId: number) =>
  api<RegisterFamilyDetail>(`proceedings/${encodeURIComponent(code)}/documents/${familyId}/events/${eventId}`, {
    method: "DELETE",
  });

export const recordCourtTimelineEvent = (code: string, body: Record<string, unknown>) =>
  api<{ id: number; title: string }>(`proceedings/${encodeURIComponent(code)}/court-timeline`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export function getCourtTimeline(
  code: string,
  params: {
    kind?: string;
    homeClass?: number | null;
    partyId?: number | null;
    parties?: PartySelection;
    claim?: string;
    order?: "asc" | "desc";
  } = {},
) {
  const qs = new URLSearchParams();
  if (params.kind) qs.set("kind", params.kind);
  if (params.homeClass) qs.set("class", String(params.homeClass));
  if (params.partyId) qs.set("party", String(params.partyId));
  appendPartyFilters(qs, params.parties);
  if (params.claim) qs.set("claim", params.claim);
  if (params.order === "desc") qs.set("order", "desc");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return api<CourtTimelineResponse>(`proceedings/${encodeURIComponent(code)}/court-timeline${suffix}`);
}

/** The pleading versions (newest first) whose file is this evidence version. */
export const pleadingVersionsForSource = (code: string, label: string, version: number) =>
  api<{ family_id: number; version_id: number; version_number: number; display_label: string }[]>(
    `proceedings/${encodeURIComponent(code)}/documents/pleading-versions?label=${encodeURIComponent(label)}&version=${version}`,
  );

export const listVersionParagraphs = (code: string, familyId: number, versionId: number) =>
  api<VersionParagraphsResponse>(
    `proceedings/${encodeURIComponent(code)}/documents/${familyId}/versions/${versionId}/paragraphs`,
  );

export interface DetectParagraphsResponse extends VersionParagraphsResponse {
  detected: number;
  created: number;
  skipped: number;
  parts: string[];
}

/** Find numbered paragraphs in the version's stored text and add the ones not recorded yet. */
export const detectVersionParagraphs = (code: string, familyId: number, versionId: number) =>
  api<DetectParagraphsResponse>(
    `proceedings/${encodeURIComponent(code)}/documents/${familyId}/versions/${versionId}/paragraphs/detect`,
    { method: "POST" },
  );

/** Where a paragraph edit is sent, relative to the version's paragraphs URL. */
export type ParagraphEditCall = { path: string; method: "POST" | "PATCH" | "PUT" | "DELETE"; body?: Record<string, unknown> };

/** Send a paragraph edit, or its dry run (which reports the label changes and saves nothing). */
export function sendParagraphEdit(
  code: string,
  familyId: number,
  versionId: number,
  call: ParagraphEditCall,
  dryRun: true,
): Promise<ParagraphEditPreview>;
export function sendParagraphEdit(
  code: string,
  familyId: number,
  versionId: number,
  call: ParagraphEditCall,
  dryRun?: false,
): Promise<ParagraphEditResponse>;
export function sendParagraphEdit(
  code: string,
  familyId: number,
  versionId: number,
  call: ParagraphEditCall,
  dryRun = false,
) {
  const base = `proceedings/${encodeURIComponent(code)}/documents/${familyId}/versions/${versionId}`;
  const body = { ...(call.body ?? {}), ...(dryRun ? { dry_run: true } : {}) };
  return api<ParagraphEditResponse | ParagraphEditPreview>(`${base}/${call.path}`, {
    method: call.method,
    body: JSON.stringify(body),
  });
}

/** The paragraph edits the worksheet sends (see register/paragraph_api.py). */
export const paragraphEdits = {
  add: (body: Record<string, unknown>): ParagraphEditCall => ({ path: "paragraphs", method: "POST", body }),
  patch: (id: number, body: Record<string, unknown>): ParagraphEditCall => ({ path: `paragraphs/${id}`, method: "PATCH", body }),
  remove: (id: number): ParagraphEditCall => ({ path: `paragraphs/${id}`, method: "DELETE" }),
  split: (id: number, offsets: number[]): ParagraphEditCall => ({ path: `paragraphs/${id}/split`, method: "POST", body: { offsets } }),
  merge: (id: number, withWhich: "previous" | "next"): ParagraphEditCall => ({
    path: `paragraphs/${id}/merge`,
    method: "POST",
    body: { with: withWhich },
  }),
  move: (id: number, direction: "up" | "down"): ParagraphEditCall => ({
    path: `paragraphs/${id}/move`,
    method: "POST",
    body: { direction },
  }),
  style: (part: string, style: Record<string, unknown>): ParagraphEditCall => ({
    path: "paragraph-styles",
    method: "PUT",
    body: { part, ...style },
  }),
};

export const linkParagraphsClaim = (code: string, body: Record<string, unknown>) =>
  api<{ claim: { id: number; local_id: string; title: string }; linked: number }>(
    `proceedings/${encodeURIComponent(code)}/documents/link-claim`,
    {
      method: "POST",
      body: JSON.stringify(body),
    },
  );

export const linkParagraphsToClaim = linkParagraphsClaim;

export const matchResponse = (code: string, body: Record<string, unknown>) =>
  api<{ matches: unknown[] }>(`proceedings/${encodeURIComponent(code)}/documents/match-response`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const matchResponseToParagraphs = matchResponse;

export const suggestVersionMatches = (code: string, familyId: number, versionId: number) =>
  api<SuggestMatchesResponse>(
    `proceedings/${encodeURIComponent(code)}/documents/${familyId}/versions/${versionId}/suggest-matches`,
    {
      method: "POST",
    },
  );

export function compareDocumentVersions(
  code: string,
  familyId: number,
  params: { fromVersionId: number; toVersionId: number; recompute?: boolean },
) {
  const qs = new URLSearchParams({
    from_version_id: String(params.fromVersionId),
    to_version_id: String(params.toVersionId),
    recompute: params.recompute ? "1" : "0",
  });
  return api<ParagraphComparisonResponse>(
    `proceedings/${encodeURIComponent(code)}/documents/${familyId}/compare?${qs.toString()}`,
  );
}

export const confirmParagraphComparison = (
  code: string,
  familyId: number,
  body: ConfirmParagraphComparisonPayload,
) =>
  api<ConfirmParagraphComparisonResponse>(
    `proceedings/${encodeURIComponent(code)}/documents/${familyId}/compare/confirm`,
    {
      method: "POST",
      body: JSON.stringify(body),
    },
  );

export function listReviewQueue(
  code: string,
  params: {
    status?: "open" | "all" | ReviewQueueStatus;
    category?: ReviewQueueCategory | null;
    familyId?: number | null;
  } = {},
) {
  const qs = new URLSearchParams();
  if (params.status) qs.set("status", params.status);
  if (params.category) qs.set("category", params.category);
  if (params.familyId) qs.set("family_id", String(params.familyId));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return api<ReviewQueueResponse>(`proceedings/${encodeURIComponent(code)}/review-queue${suffix}`);
}

export const resolveReviewQueueItem = (
  code: string,
  itemId: number,
  body: { status: ReviewQueueStatus; resolution_note?: string; relink?: RelinkChoice },
) =>
  api<ReviewQueueItem>(
    `proceedings/${encodeURIComponent(code)}/review-queue/${itemId}/resolve`,
    {
      method: "POST",
      body: JSON.stringify(body),
    },
  );

export const relinkOptions = (code: string, itemId: number) =>
  api<RelinkOptions>(`proceedings/${encodeURIComponent(code)}/review-queue/${itemId}/relink`);

export const undoParagraphComparison = (code: string, familyId: number, fromVersionId: number, toVersionId: number) =>
  api<{ links_removed: number; checks_removed: number }>(
    `proceedings/${encodeURIComponent(code)}/documents/${familyId}/compare/undo`,
    { method: "POST", body: JSON.stringify({ from_version_id: fromVersionId, to_version_id: toVersionId }) },
  );

const docUrl = (code: string, familyId: number, rest = "") =>
  `proceedings/${encodeURIComponent(code)}/documents/${familyId}${rest}`;
const send = (method: string, body?: Record<string, unknown>) => ({
  method,
  ...(body ? { body: JSON.stringify(body) } : {}),
});

/** Rename a document: title, short name, other names (keep_old_name keeps the old title among them). */
export const renameDocument = (code: string, familyId: number, body: Record<string, unknown>) =>
  api<RegisterFamilyDetail>(docUrl(code, familyId, "/names"), send("PATCH", body));

export const addDraft = (code: string, familyId: number, body: Record<string, unknown>) =>
  api<RegisterFamilyDetail>(docUrl(code, familyId, "/drafts"), send("POST", body));

export const deleteDraft = (code: string, familyId: number, draftId: number) =>
  api<RegisterFamilyDetail>(docUrl(code, familyId, `/drafts/${draftId}`), send("DELETE", {}));

export const makeDraftVersion = (code: string, familyId: number, draftId: number, body: Record<string, unknown>) =>
  api<RegisterFamilyDetail>(docUrl(code, familyId, `/drafts/${draftId}/make-version`), send("POST", body));

export const addVersionFile = (code: string, familyId: number, versionId: number, body: Record<string, unknown>) =>
  api<RegisterFamilyDetail>(docUrl(code, familyId, `/versions/${versionId}/files`), send("POST", body));

export const deleteVersionFile = (code: string, familyId: number, versionId: number, fileId: number) =>
  api<RegisterFamilyDetail>(docUrl(code, familyId, `/versions/${versionId}/files/${fileId}`), send("DELETE", {}));

/** Deleting a version answers with the document, or {deleted_document} when it was the only version. */
export const removeVersion = (code: string, familyId: number, versionId: number) =>
  api<RegisterFamilyDetail | { deleted_document: number }>(docUrl(code, familyId, `/versions/${versionId}/remove`),
    send("POST", {}));

/** Delete a court document: its versions, drafts and files (the files go to the Trash). */
export const deleteDocument = (code: string, familyId: number) =>
  api<{ deleted_document: number }>(docUrl(code, familyId, "/remove"), send("POST", {}));

/** Copy a court document's (or letter's) file into Evidence; the original stays. Answers with the new EV label. */
export const markAsEvidence = (code: string, label: string, version?: number | null, acquisitionId?: number) =>
  api<{ label: string; copied_from: string; copied_from_version: number }>(
    `proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label)}/mark-as-evidence`,
    send("POST", { version: version || undefined, acquisition_id: acquisitionId }),
  );

/** Answers with the detail of the document the version moved to. */
export const moveVersion = (code: string, familyId: number, versionId: number, toFamilyId: number) =>
  api<RegisterFamilyDetail>(docUrl(code, familyId, `/versions/${versionId}/move`), send("POST", { family_id: toFamilyId }));

/** Read-only full proceeding register reconstruction as of a YYYY-MM-DD court date. */
export const getRegisterAsOf = (code: string, date: string, branch?: DocumentFamilyBranch | null) => {
  const qs = new URLSearchParams({ date });
  if (branch) qs.set("branch", branch);
  return api<RegisterAsOfResponse>(
    `proceedings/${encodeURIComponent(code)}/register/as-of?${qs.toString()}`,
  );
};

/** What a pleading said at a paragraph, in a version or on a date, and what became of it since. Read-only. */
export const getPleadingHistory = (code: string, familyId: number, at: HistoryWhere) => {
  const query = new URLSearchParams();
  if (at.paragraph) query.set("paragraph", String(at.paragraph));
  else if (at.version) query.set("version", String(at.version));
  else if (at.on) query.set("date", at.on);
  return api<PleadingHistory>(`${docUrl(code, familyId, "/history")}?${query}`);
};

/** Read-only single document family reconstruction as of a YYYY-MM-DD court date. */
export const getDocumentFamilyAsOf = (code: string, familyId: number, date: string) =>
  api<DocumentFamilyAsOfResponse>(
    `${docUrl(code, familyId, "/as-of")}?date=${encodeURIComponent(date)}`,
  );
