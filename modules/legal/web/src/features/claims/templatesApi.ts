import { api } from "@caseorg/api-client/api";

export interface TemplateNode {
  text: string;
  children: TemplateNode[];
}

export interface ClaimTemplate {
  id: number;
  name: string;
  jurisdiction: string;
  source_note: string;
  reviewed_on: string | null;
  built_in: boolean;
  add_to_new_cases: boolean;
  element_count: number;
  elements: TemplateNode[];
}

export const templatesKey = ["claim-templates"] as const;

export const listTemplates = () => api<ClaimTemplate[]>("analysis/claim-templates");

export const updateTemplate = (id: number, body: Partial<Pick<ClaimTemplate, "name" | "add_to_new_cases">>) =>
  api<ClaimTemplate>(`analysis/claim-templates/${id}`, { method: "PATCH", body: JSON.stringify(body) });

export const applyTemplate = (code: string, id: number, confirm = false) =>
  api<{ local_id: string; title: string; elements: number }>(
    `proceedings/${encodeURIComponent(code)}/analysis/claim-templates/${id}/apply`,
    { method: "POST", body: JSON.stringify({ confirm }) },
  );

export const saveAsTemplate = (code: string, localId: string, name: string, addToNewCases: boolean) =>
  api<ClaimTemplate>(
    `proceedings/${encodeURIComponent(code)}/claims/${encodeURIComponent(localId)}/save-as-template`,
    { method: "POST", body: JSON.stringify({ name, add_to_new_cases: addToNewCases }) },
  );

export const setClaimOrder = (code: string, localIds: string[]) =>
  api<{ order: string[] }>(`proceedings/${encodeURIComponent(code)}/claims/order`, {
    method: "POST",
    body: JSON.stringify({ local_ids: localIds }),
  });
