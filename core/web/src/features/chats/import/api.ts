import { api, ApiError } from "@caseorg/api-client/api";
import type {
  ChatImportFields,
  ChatPathResponse,
  ChatProfilesResponse,
  ChatUploadResponse,
  FolderListing,
  PurviewResponse,
} from "./types";

/** Browser uploads above this are refused by the server (documents/vault.py MAX_UPLOAD_BYTES). */
export const MAX_UPLOAD_BYTES = 512 * 1024 * 1024;

export const profilesKey = ["chats", "profiles"] as const;
export const folderKey = (path: string) => ["chats", "import-folder", path] as const;

/** 32 hex characters: valid for the server's 8–64 [A-Za-z0-9_-] rule. */
export function newRequestId(): string {
  return crypto.randomUUID().replace(/-/g, "");
}

export function fetchProfiles(): Promise<ChatProfilesResponse> {
  return api<ChatProfilesResponse>("chats/profiles");
}

export function listFolder(path: string): Promise<FolderListing> {
  return api<FolderListing>(`chats/import-folder?path=${encodeURIComponent(path)}`);
}

export function uploadChats(
  files: { file: File; name: string; requestId: string }[],
  fields: ChatImportFields,
): Promise<ChatUploadResponse> {
  const body = new FormData();
  for (const f of files) {
    body.append("files", f.file, f.name);
    body.append("request_ids", f.requestId);
  }
  for (const [key, value] of Object.entries(compact(fields))) body.append(key, String(value));
  return api<ChatUploadResponse>("chats/import", { method: "POST", body });
}

export function importPath(path: string, requestId: string, fields: ChatImportFields): Promise<ChatPathResponse> {
  return api<ChatPathResponse>("chats/import-path", {
    method: "POST",
    body: JSON.stringify({ ...compact(fields), path, request_id: requestId }),
  });
}

/** One page of a Purview export folder; call again with `next_offset` until it is null. */
export function importPurview(path: string, fields: ChatImportFields, offset: number): Promise<PurviewResponse> {
  const { proceeding, method, received_from, received_on } = fields;
  return api<PurviewResponse>("chats/import-purview", {
    method: "POST",
    body: JSON.stringify({ proceeding, method, received_from, ...(received_on ? { received_on } : {}), path, offset }),
  });
}

/** Drop the optional date when blank: the server's DateField rejects "". */
function compact(fields: ChatImportFields): Partial<ChatImportFields> {
  const { received_on, ...rest } = fields;
  return received_on ? { ...rest, received_on } : rest;
}

/** A readable message from an ApiError, including DRF field errors that carry no `detail`. */
export function errorText(e: unknown): string {
  if (e instanceof ApiError && e.data && !("detail" in e.data)) {
    const parts = Object.entries(e.data).map(([field, v]) => `${field}: ${Array.isArray(v) ? v.join(" ") : String(v)}`);
    if (parts.length) return parts.join("; ");
  }
  return (e as Error)?.message || "Import failed";
}

export function formatBytes(n: number | null | undefined): string {
  if (n == null) return "";
  if (n < 1024) return `${n} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v < 10 ? v.toFixed(1) : Math.round(v)} ${units[i]}`;
}
