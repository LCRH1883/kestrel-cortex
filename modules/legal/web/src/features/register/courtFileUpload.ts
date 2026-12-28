import { apiUrl, csrfHeader, type ImportResponse } from "@caseorg/api-client/api";

/** Upload a file into the case's vault, kept under "Court documents" (not in the evidence list). */
export async function uploadCourtFile(file: File, proceeding: string, title: string): Promise<ImportResponse> {
  const form = new FormData();
  form.append("file", file);
  form.append("proceeding", proceeding);
  form.append("request_id", crypto.randomUUID().replace(/-/g, ""));
  form.append("method", "filed");
  form.append("placed_in", "court_documents");
  if (title.trim()) form.append("title", title.trim());
  const res = await fetch(apiUrl("imports"), {
    method: "POST",
    headers: { "X-CSRFToken": csrfHeader() },
    body: form,
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail ?? `Upload failed (${res.status})`);
  return body as ImportResponse;
}

/** The same for a document being added to the register, saying how it came in. */
export async function uploadToVault(file: File, proceeding: string, title: string, method: string): Promise<ImportResponse> {
  const form = new FormData();
  form.append("file", file);
  form.append("proceeding", proceeding);
  form.append("request_id", crypto.randomUUID().replace(/-/g, ""));
  form.append("method", method);
  // A court document lives under Court documents, not in the evidence list.
  form.append("placed_in", "court_documents");
  if (title.trim()) form.append("title", title.trim());
  const res = await fetch(apiUrl("imports"), {
    method: "POST",
    headers: { "X-CSRFToken": csrfHeader() },
    body: form,
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail ?? `Upload failed (${res.status})`);
  return body as ImportResponse;
}
