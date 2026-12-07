// Types mirroring core/caseorg_core/chats/api.py (import endpoints only).

export interface ChatProfileSummary {
  key: string;
  label: string;
  platform: string;
}

export interface ChatProfilesResponse {
  profiles: ChatProfileSummary[];
  /** True when the server has at least one import folder (CHAT_IMPORT_DIRS). */
  import_folders: boolean;
}

export type DateOrderValue = "" | "ymd" | "dmy" | "mdy";

export interface ChatWarning {
  code: string;
  message: string;
}

export interface PreviewMessage {
  seq: number;
  sent_raw: string;
  sent_at: string | null;
  sent_local: string | null;
  sender: string;
  direction: string;
  kind: string;
  body: string;
  lines: [number, number];
}

export interface ChatPreview {
  profile_key: string;
  scores: Record<string, number>;
  encoding: string;
  date_order: DateOrderValue;
  date_ambiguous: boolean;
  date_reason: string;
  warnings: ChatWarning[];
  meta: Record<string, unknown>;
  senders: Record<string, number>;
  messages: PreviewMessage[];
}

export type ChatImportStatus = "imported" | "replayed" | "error";

export interface ChatImportResult {
  filename: string;
  request_id: string;
  status: ChatImportStatus;
  label?: string;
  version?: number;
  title?: string;
  source_id?: number;
  duplicate_of?: string[];
  duplicate_elsewhere?: boolean;
  /** Other files of an export folder, stored as attachments by a background job. */
  companions_queued?: number;
  /** Subfolders of an export folder that were not imported. */
  skipped?: string[];
  preview?: ChatPreview;
  preview_error?: string;
  errors?: string[];
}

export interface ChatUploadResponse {
  proceeding: string | null;
  results: ChatImportResult[];
}

/** POST chats/import-path: one result, without `filename`. */
export type ChatPathResponse = Omit<ChatImportResult, "filename"> & { proceeding: string | null };

export interface FolderEntry {
  name: string;
  dir: boolean;
  size: number | null;
  /** A .txt or .zip file that can be imported on its own. */
  chat: boolean;
}

export interface FolderListing {
  root: string;
  path: string;
  relative: string;
  parent: string | null;
  entries: FolderEntry[];
}

/** What the folder picker selected: a chat file, or a whole export folder. */
export interface PickedPath {
  path: string;
  name: string;
  dir: boolean;
}

/** Shared settings sent with every import (multipart fields or JSON keys). */
export interface ChatImportFields {
  proceeding: string;
  method: string;
  received_from: string;
  received_on: string;
  timezone: string;
  timezone_confirmed: boolean;
  date_order: DateOrderValue;
  self_name: string;
  profile_key: string;
  title: string;
}
