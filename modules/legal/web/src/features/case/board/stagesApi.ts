import { api } from "@caseorg/api-client/api";
import type { CaseStage } from "./board";

export const stagesKey = ["case-stages"] as const;

export const listStages = () => api<CaseStage[]>("case-stages");

export const addStage = (name: string) => api<CaseStage>("case-stages", { method: "POST", body: JSON.stringify({ name }) });

export const updateStage = (id: number, body: Partial<Pick<CaseStage, "name" | "hidden">>) =>
  api<CaseStage>(`case-stages/${id}`, { method: "PATCH", body: JSON.stringify(body) });

export const orderStages = (ids: number[]) =>
  api<CaseStage[]>("case-stages/order", { method: "POST", body: JSON.stringify({ ids }) });

export const moveCase = (code: string, stage: number | null) =>
  api<{ code: string; stage: number | null; stage_name: string }>(`proceedings/${encodeURIComponent(code)}/stage`, {
    method: "POST",
    body: JSON.stringify({ stage }),
  });
