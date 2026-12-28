import type { MailFolderRow } from "./mailFolderOptions";

/** Mail accounts (Settings → Mail accounts): what the server sends about an account, its folders and its messages. */
export interface SyncStateRow {
  folder: string;
  uidvalidity: number | null;
  last_uid: number;
  last_synced_at: string | null;
  last_error: string;
}

export interface MailAccountRow {
  id: number;
  name: string;
  kind: "imap" | "microsoft_graph";
  kind_label: string;
  graph_connected: boolean;
  auto_sync: boolean;
  host: string;
  port: number;
  use_tls: boolean;
  username: string;
  secret_env_var: string;
  secret_configured: boolean;
  client_secret_configured: boolean;
  tenant_id: string;
  client_id: string;
  default_folder: string;
  shared_mailbox: string;
  allowed_folders: string[];
  /** Selected folders whose mail was sent by you (e.g. Sent Items). */
  sent_folders: string[];
  required_tags: string[];
  tag_match_mode: "any" | "all";
  auto_apply_tags: boolean;
  custodian: string;
  enabled: boolean;
  archived_count?: number;
  sync_states: SyncStateRow[];
}

export interface FolderListResponse {
  account_id: number;
  shared_mailbox: string;
  allowed_folders: string[];
  folders: MailFolderRow[];
}

export interface PreviewMessage {
  remote_id: string;
  uid: number | null;
  folder: string;
  subject: string;
  sender: string;
  recipients: string[];
  sent_at: string | null;
  size: number | null;
  has_attachments: boolean;
  message_id_header: string;
  tags: string[];
  already_archived?: boolean;
}

export interface PreviewResponse {
  account_id: number;
  folder: string;
  shared_mailbox: string;
  applied_tags: string[];
  uidvalidity: number | null;
  uidvalidity_changed: boolean;
  archived_hidden_count?: number;
  next_cursor?: string;
  messages: PreviewMessage[];
}

export interface ImportEntry {
  remote_id: string;
  request_id: string;
  label: string;
  parse_status: string;
  parse_message: string;
  children: string[];
  errors: string[];
  tags: string[];
}

export interface ImportResponse {
  proceeding: string | null;
  account_id: number;
  folder: string;
  shared_mailbox: string;
  uidvalidity: number | null;
  uidvalidity_changed: boolean;
  imported: ImportEntry[];
  skipped: ImportEntry[];
  filtered_out: { remote_id: string; tags: string[]; detail: string }[];
  errors: { remote_id: string; detail: string }[];
}

export interface ArchivedRow {
  id: number;
  folder: string;
  remote_id: string;
  message_id_header: string;
  evidence_label: string;
  still_in_app: boolean;
  archived_at: string;
}
