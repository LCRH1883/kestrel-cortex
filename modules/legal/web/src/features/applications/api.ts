import { api } from "@caseorg/api-client/api";
import type { SuggestionRun } from "../analysis/suggestions/types";
import type { OrderSuggestion } from "./orderSuggestion";
import type { DirectOrder, OrderRequirements, RequirementBody } from "./requirementTypes";
import type {
  ApplicationDetail,
  ApplicationMaterialItem,
  ApplicationRequestItem,
  ApplicationSummary,
  AttachMaterialPayload,
  CreateApplicationPayload,
  CreateDeterminationPayload,
  CreateRequestPayload,
  DeterminationItem,
  HearingOccurrenceItem,
  HearingPayload,
  OrderDocument,
  OrderTermItem,
  RequestResponsePositionItem,
  UpdateApplicationPayload,
  UpdateOrderTermPayload,
  UpsertPositionPayload,
} from "./types";

const base = (code: string) => `proceedings/${encodeURIComponent(code)}/applications`;

/** Made orders and reasons in the case, for saying where the court wrote something. */
export const listOrderDocuments = (code: string) =>
  api<OrderDocument[]>(`proceedings/${encodeURIComponent(code)}/order-documents`);

/** What the orders of the whole case tell someone to do. */
export const listOrderRequirements = (code: string) =>
  api<OrderRequirements>(`proceedings/${encodeURIComponent(code)}/order-requirements`);

/** Ask AI to read one order. What it finds waits as suggestions. */
export const findInOrder = (code: string, versionId: number) =>
  api<SuggestionRun>(`proceedings/${encodeURIComponent(code)}/order-requirements/find`, { method: "POST", body: JSON.stringify({ version_id: versionId }) });

const proposals = (code: string) => `proceedings/${encodeURIComponent(code)}/ai/proposals`;

/** What AI found in orders and nobody has decided, in the order it was found. */
export const listOrderSuggestions = async (code: string) =>
  (await api<{ proposals: OrderSuggestion[] }>(`${proposals(code)}?kind=requirement&status=pending`)).proposals.sort((a, b) => a.id - b.id);

export const decideOrderSuggestion = (code: string, id: number, decision: "accept" | "reject", body: { title?: string; payload?: object }) =>
  api<{ proposal: { created_object_id: string } }>(`${proposals(code)}/${id}/${decision}`, { method: "POST", body: JSON.stringify(body) });

export const listApplications = (code: string) =>
  api<{ applications: ApplicationSummary[] }>(base(code));

export const createApplication = (code: string, body: CreateApplicationPayload) =>
  api<ApplicationDetail>(base(code), {
    method: "POST",
    body: JSON.stringify(body),
  });

export const getApplication = (code: string, appId: number) =>
  api<ApplicationDetail>(`${base(code)}/${appId}`);

export const updateApplication = (code: string, appId: number, body: UpdateApplicationPayload) =>
  api<ApplicationDetail>(`${base(code)}/${appId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export const createApplicationRequest = (code: string, appId: number, body: CreateRequestPayload) =>
  api<ApplicationRequestItem>(`${base(code)}/${appId}/requests`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const upsertRequestPosition = (
  code: string,
  appId: number,
  reqId: number,
  body: UpsertPositionPayload,
) =>
  api<RequestResponsePositionItem>(`${base(code)}/${appId}/requests/${reqId}/positions`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const attachApplicationMaterial = (
  code: string,
  appId: number,
  body: AttachMaterialPayload,
) =>
  api<ApplicationMaterialItem>(`${base(code)}/${appId}/materials`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const deleteApplicationMaterial = (code: string, appId: number, matId: number) =>
  api<{ deleted: boolean } | undefined>(`${base(code)}/${appId}/materials/${matId}`, {
    method: "DELETE",
  });

export const createHearingOccurrence = (code: string, appId: number, body: HearingPayload) =>
  api<HearingOccurrenceItem>(`${base(code)}/${appId}/hearings`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const updateHearingOccurrence = (
  code: string,
  appId: number,
  hearingId: number,
  body: HearingPayload,
) =>
  api<HearingOccurrenceItem>(`${base(code)}/${appId}/hearings/${hearingId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export const recordDetermination = (
  code: string,
  appId: number,
  body: CreateDeterminationPayload,
) =>
  api<{ determination: DeterminationItem; application: ApplicationDetail }>(
    `${base(code)}/${appId}/determinations`,
    {
      method: "POST",
      body: JSON.stringify(body),
    },
  );

/** A term's address. One of an order made without an application has none in it. */
const termPath = (code: string, appId: number | null, termId: number) =>
  appId ? `${base(code)}/${appId}/terms/${termId}` : `proceedings/${encodeURIComponent(code)}/order-terms/${termId}`;

export const createTaskFromTerm = (code: string, appId: number | null, termId: number) =>
  api<{
    task: { id: number; title: string; status: string; due_date: string | null };
    term: OrderTermItem;
  }>(`${termPath(code, appId, termId)}/create-task`, {
    method: "POST",
    body: JSON.stringify({}),
  });

export const updateOrderTerm = (
  code: string,
  appId: number | null,
  termId: number,
  body: UpdateOrderTermPayload,
) =>
  api<OrderTermItem>(termPath(code, appId, termId), {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export const addOrderTerm = (code: string, appId: number | null, resultId: number, body: RequirementBody) =>
  api<OrderTermItem>(appId ? `${base(code)}/${appId}/determinations/${resultId}/terms`
    : `proceedings/${encodeURIComponent(code)}/order-results/${resultId}/terms`, {
    method: "POST",
    body: JSON.stringify(body),
  });

/** What an order made without an application requires; the order itself is recorded with its first one. */
export const addDirectOrderTerm = (code: string, body: RequirementBody & DirectOrder) =>
  api<OrderTermItem>(`proceedings/${encodeURIComponent(code)}/order-requirements`, { method: "POST", body: JSON.stringify(body) });

export const deleteOrderTerm = (code: string, appId: number | null, termId: number) =>
  api<undefined>(termPath(code, appId, termId), { method: "DELETE" });
