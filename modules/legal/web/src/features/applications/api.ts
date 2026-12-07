import { api } from "@caseorg/api-client/api";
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
  OrderTermItem,
  RequestResponsePositionItem,
  UpdateApplicationPayload,
  UpdateOrderTermPayload,
  UpdateRequestPayload,
  UpsertPositionPayload,
} from "./types";

const base = (code: string) => `proceedings/${encodeURIComponent(code)}/applications`;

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

export const updateApplicationRequest = (
  code: string,
  appId: number,
  reqId: number,
  body: UpdateRequestPayload,
) =>
  api<ApplicationRequestItem>(`${base(code)}/${appId}/requests/${reqId}`, {
    method: "PATCH",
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

export const createTaskFromTerm = (code: string, appId: number, termId: number) =>
  api<{
    task: { id: number; title: string; status: string; due_date: string | null };
    term: OrderTermItem;
  }>(`${base(code)}/${appId}/terms/${termId}/create-task`, {
    method: "POST",
    body: JSON.stringify({}),
  });

export const updateOrderTerm = (
  code: string,
  appId: number,
  termId: number,
  body: UpdateOrderTermPayload,
) =>
  api<OrderTermItem>(`${base(code)}/${appId}/terms/${termId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
