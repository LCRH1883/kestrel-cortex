import { api, apiUrl, csrfHeader } from "@caseorg/api-client/api";
import type { Delivery, DeliveryMethod, EditionDetail, EntryRow, Format, ItemProductionStatus, LeakFinding, Preflight, ProductionRow, ScheduleDetail,
  ScheduleRow, ScheduleSummary } from "./types";

const P = (code: string) => `proceedings/${encodeURIComponent(code)}`;
export type RedactionRectangle = { page: number; x: number; y: number; width: number; height: number };

const evidencePath = (code: string, label: string) => `${P(code)}/evidence/${encodeURIComponent(label)}`;
const json = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

export const productionKeys = {
  list: (code: string) => ["productions", code] as const,
  edition: (code: string, id: number | null) => ["production-edition", code, id] as const,
  preflight: (code: string, id: number | null) => ["production-preflight", code, id] as const,
  item: (code: string, label: string) => ["production-status", code, label] as const,
};

export const productionApi = {
  list: (code: string) => api<ProductionRow[]>(`${P(code)}/productions`),
  create: (code: string, title: string, recipient: string) =>
    api<ProductionRow>(`${P(code)}/productions`, json({ title, recipient })),
  newEdition: (code: string, productionId: number, copyFrom: number | null) =>
    api<EditionDetail>(`${P(code)}/productions/${productionId}/editions`, json({ copy_from: copyFrom })),
  edition: (code: string, id: number) => api<EditionDetail>(`${P(code)}/production-editions/${id}`),
  setDefaultFormat: (code: string, id: number, format: Format, applyToAll: boolean) =>
    api<EditionDetail>(`${P(code)}/production-editions/${id}`, {
      method: "PATCH", body: JSON.stringify({ format_default: format, apply_to_all: applyToAll }),
    }),
  addEntry: (code: string, id: number, label: string, version?: number) =>
    api<EntryRow>(`${P(code)}/production-editions/${id}/entries`, json({ label, version })),
  setFormat: (code: string, id: number, entryId: number, format: Format) =>
    api<EntryRow>(`${P(code)}/production-editions/${id}/entries/${entryId}`, {
      method: "PATCH", body: JSON.stringify({ format }),
    }),
  setBatesPages: (code: string, id: number, entryId: number, batesPages: EntryRow["bates_pages"]) =>
    api<EntryRow>(`${P(code)}/production-editions/${id}/entries/${entryId}`, {
      method: "PATCH", body: JSON.stringify({ bates_pages: batesPages }),
    }),
  removeEntry: (code: string, id: number, entryId: number) =>
    api<void>(`${P(code)}/production-editions/${id}/entries/${entryId}`, { method: "DELETE" }),
  preflight: (code: string, id: number) => api<Preflight>(`${P(code)}/production-editions/${id}/preflight`),
  freeze: (code: string, id: number) => api<EditionDetail>(`${P(code)}/production-editions/${id}/freeze`, { method: "POST" }),
  makePdf: (code: string, id: number, entryId: number) =>
    api<{ detail: string }>(`${P(code)}/production-editions/${id}/entries/${entryId}/make-pdf`, { method: "POST" }),
  itemStatus: (code: string, label: string) =>
    api<ItemProductionStatus>(`${P(code)}/evidence/${encodeURIComponent(label)}/production-status`),
  recordDelivery: (code: string, id: number, body: { delivered_on: string; method: DeliveryMethod; recipient: string; note: string }) =>
    api<Delivery>(`${P(code)}/production-editions/${id}/deliveries`, json(body)),
  redactionPreview: async (code: string, label: string, version: number, page: number, signal: AbortSignal) => {
    const response = await fetch(apiUrl(`${evidencePath(code, label)}/redaction-preview/${version}/${page}`),
      { credentials: "same-origin", signal });
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      throw new Error(body?.detail || "The PDF page could not be loaded.");
    }
    const pageCount = Number(response.headers.get("X-Page-Count"));
    if (!Number.isInteger(pageCount) || pageCount < page) {
      throw new Error("The PDF preview returned an invalid page count.");
    }
    return { image: await response.blob(), pageCount };
  },
  createRedactedCopy: (code: string, label: string, version: number, rectangles: RedactionRectangle[]) =>
    api<{ version: number; source_version: number }>(`${evidencePath(code, label)}/redacted-copies`,
      json({ version, rectangles })),
  confirmRedaction: (code: string, label: string, version: number, authorizeSharing: boolean) =>
    api<unknown>(`${P(code)}/evidence/${encodeURIComponent(label)}/redaction-confirmations`,
      json({ version, confirmed: true, authorize_sharing: authorizeSharing })),
};

export type ExportKind = "folder" | "private-log";

/** A refused or failed export, with what the server said. */
export interface ExportFailure {
  status: number;
  detail: string;
  findings?: LeakFinding[];
  blocked?: { production_number: string; label: string; message: string }[];
}

/** Download the production folder or the private log (ZIP). Returns the file name, or the failure. */
export async function downloadExport(code: string, editionId: number, kind: ExportKind): Promise<{ filename: string } | ExportFailure> {
  const res = await fetch(apiUrl(`${P(code)}/production-editions/${editionId}/export/${kind}`), {
    method: "POST",
    credentials: "same-origin",
    headers: { "X-CSRFToken": csrfHeader(), Accept: "application/zip, application/json" },
  });
  if (!res.ok) {
    const failure: ExportFailure = { status: res.status, detail: res.statusText || "The export failed." };
    try {
      const body = await res.json();
      if (typeof body.detail === "string") failure.detail = body.detail;
      if (Array.isArray(body.findings)) failure.findings = body.findings;
      if (Array.isArray(body.blocked)) failure.blocked = body.blocked;
    } catch {
      /* not JSON: keep the status text */
    }
    return failure;
  }
  const blob = await res.blob();
  const match = (res.headers.get("Content-Disposition") ?? "").match(/filename="([^"]+)"/);
  const filename = match ? match[1] : `production-${editionId}-${kind}.zip`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  return { filename };
}

// ---- Draft privilege list ----

export const scheduleKeys = {
  list: (code: string) => ["privilege-schedules", code] as const,
  detail: (code: string, id: number | null) => ["privilege-schedule", code, id] as const,
};

export const scheduleApi = {
  list: (code: string) => api<ScheduleSummary[]>(`${P(code)}/privilege-schedules`),
  start: (code: string) => api<ScheduleDetail>(`${P(code)}/privilege-schedules`, json({})),
  detail: (code: string, id: number) => api<ScheduleDetail>(`${P(code)}/privilege-schedules/${id}`),
  approve: (code: string, id: number) =>
    api<ScheduleDetail>(`${P(code)}/privilege-schedules/${id}/approve`, json({ checked: true })),
  setDate: (code: string, id: number, rowId: number, docDate: string | null) =>
    api<ScheduleRow>(`${P(code)}/privilege-schedules/${id}/rows/${rowId}`, {
      method: "PATCH", body: JSON.stringify({ doc_date: docDate }),
    }),
  removeRow: (code: string, id: number, rowId: number) =>
    api<void>(`${P(code)}/privilege-schedules/${id}/rows/${rowId}`, { method: "DELETE" }),
  setDescription: (code: string, id: number, rowId: number, description: string) =>
    api<ScheduleRow>(`${P(code)}/privilege-schedules/${id}/rows/${rowId}/description`, json({ description })),
};

/** Download the approved list as Word or PDF. Returns the file name, or the failure. */
export async function downloadSchedule(code: string, id: number, fmt: "docx" | "pdf"): Promise<{ filename: string; verified: boolean } | ExportFailure> {
  const res = await fetch(apiUrl(`${P(code)}/privilege-schedules/${id}/export/${fmt}`), {
    method: "POST",
    credentials: "same-origin",
    headers: { "X-CSRFToken": csrfHeader(), Accept: "*/*" },
  });
  if (!res.ok) {
    const failure: ExportFailure = { status: res.status, detail: res.statusText || "The export failed." };
    try {
      const body = await res.json();
      if (typeof body.detail === "string") failure.detail = body.detail;
    } catch {
      /* not JSON */
    }
    return failure;
  }
  const blob = await res.blob();
  const match = (res.headers.get("Content-Disposition") ?? "").match(/filename="([^"]+)"/);
  const filename = match ? match[1] : `privilege-list-${id}.${fmt}`;
  // A PDF drawn without LibreOffice says so (on every page and in its name); the screen says so too.
  const verified = res.headers.get("X-Pdf-Verified") !== "false";
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  return { filename, verified };
}
