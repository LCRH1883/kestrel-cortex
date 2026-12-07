import { api } from "@caseorg/api-client/api";
import type {
  ConfirmParagraphComparisonPayload,
  ConfirmParagraphComparisonResponse,
  CourtTimelineResponse,
  CreateDocumentTypePayload,
  DocumentTypeItem,
  DocumentTypeOption,
  ParagraphComparisonResponse,
  RegisterFamilyDetail,
  RegisterListResponse,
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
    q?: string;
    showHistory?: boolean;
    asOf?: string | null;
  } = {},
) {
  const qs = new URLSearchParams();
  if (params.shortcut && params.shortcut !== "all") qs.set("shortcut", params.shortcut);
  if (params.homeClass) qs.set("class", String(params.homeClass));
  if (params.partyId) qs.set("party", String(params.partyId));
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
    claim?: string;
    order?: "asc" | "desc";
  } = {},
) {
  const qs = new URLSearchParams();
  if (params.kind) qs.set("kind", params.kind);
  if (params.homeClass) qs.set("class", String(params.homeClass));
  if (params.partyId) qs.set("party", String(params.partyId));
  if (params.claim) qs.set("claim", params.claim);
  if (params.order === "desc") qs.set("order", "desc");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return api<CourtTimelineResponse>(`proceedings/${encodeURIComponent(code)}/court-timeline${suffix}`);
}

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

export const addVersionParagraph = (
  code: string,
  familyId: number,
  versionId: number,
  body: Record<string, unknown>,
) =>
  api<VersionParagraphsResponse>(
    `proceedings/${encodeURIComponent(code)}/documents/${familyId}/versions/${versionId}/paragraphs`,
    {
      method: "POST",
      body: JSON.stringify(body),
    },
  );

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
  body: { status: ReviewQueueStatus; resolution_note?: string },
) =>
  api<ReviewQueueItem>(
    `proceedings/${encodeURIComponent(code)}/review-queue/${itemId}/resolve`,
    {
      method: "POST",
      body: JSON.stringify(body),
    },
  );
