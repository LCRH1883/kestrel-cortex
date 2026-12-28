import type { ImportResponse } from "@caseorg/api-client/api";

export type FileAs = "evidence" | "correspondence";
export type ImportResult =
  | { status: "done"; result: ImportResponse }
  | { status: "duplicate"; labels: string[] };

export type FileState = { requestId: string } & (
  | ImportResult
  | { status: "uploading"; progress: number }
  | { status: "error"; error: string }
);

type UploadResponse = Partial<ImportResponse> & { detail?: string; code?: string };

export function importResult(status: number, body: UploadResponse | null): ImportResult {
  if (status === 409 && body?.code === "duplicate_evidence" && body.duplicate_of?.length) {
    return { status: "duplicate", labels: body.duplicate_of };
  }
  if (status >= 200 && status < 300 && (body?.label || body?.archive)) {
    return { status: "done", result: body as ImportResponse };
  }
  throw new Error(body?.detail ?? `Upload failed (${status})`);
}

/** One file's line in the answer from POST /imports/mail-files. */
export interface MailFileResult {
  label?: string;
  status?: "imported" | "replayed" | "error";
  errors?: string[];
  maildir?: ImportResponse["maildir"];
  /** Items in the case that already hold the same file; this one is still recorded separately. */
  duplicate_of?: string[];
}

type MailUploadResponse = { proceeding?: string | null; results?: MailFileResult[]; detail?: string };

/**
 * One mail file's answer from POST /imports/mail-files (sent one file at a time) as an Add window result. Mail is
 * always correspondence; sending the same file again with its request id comes back as "Already added".
 * Only the fields the Add window reads are filled in.
 */
export function mailImportResult(status: number, body: MailUploadResponse | null): ImportResult {
  const line = body?.results?.[0];
  if (status >= 200 && status < 300 && line?.label && line.status !== "error") {
    const proceeding = body?.proceeding ?? null;
    const result = {
      label: line.label,
      title: "",
      area: "correspondence",
      proceeding,
      inbox: !proceeding,
      replayed: line.status === "replayed",
      duplicate_of: line.duplicate_of ?? [],
      duplicate_elsewhere: false,
      ...(line.maildir && { maildir: line.maildir }),
    };
    return { status: "done", result: result as unknown as ImportResponse };
  }
  throw new Error(line?.errors?.join(" ") || body?.detail || `Upload failed (${status})`);
}

export function resultArea(result: ImportResponse, fallback: FileAs): FileAs {
  if (result.area === undefined) return fallback;
  return result.area === "correspondence" ? "correspondence" : "evidence";
}

/** Removed rows no longer count. A matching file needs its own explicit confirmation, never a bulk retry. */
export function importQueue(
  files: { uid: string }[],
  states: Record<string, FileState>,
  fallback: FileAs,
) {
  const pending = new Set<string>();
  const areas = new Set<FileAs>();
  let hasErrors = false;
  let hasDuplicates = false;
  for (const { uid } of files) {
    const state = states[uid];
    if (state?.status === "done") areas.add(resultArea(state.result, fallback));
    else if (state?.status === "duplicate") hasDuplicates = true;
    else if (!state || state.status === "error") {
      pending.add(uid);
      if (state) hasErrors = true;
    }
  }
  return {
    pending,
    hasErrors,
    // An interrupted request may already have committed. Its retry must use the original case.
    lockDestination: hasErrors || hasDuplicates || areas.size > 0,
    // For a mixed batch show each actual destination instead of promising one "View" button for all.
    destination: !pending.size && areas.size === 1 && !hasDuplicates ? [...areas][0] : undefined,
  };
}

export function newRequestId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
