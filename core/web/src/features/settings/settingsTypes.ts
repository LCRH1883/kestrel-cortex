export interface AppMeta {
  version: string;
  edition: string;
  api_version: number;
  sync_protocol: number;
  commit: string;
  schema: { fingerprint: string | null; status: string };
  /** This window shows the app of another computer ("Share on my network"). */
  shared?: boolean;
}

export interface AccountInfo {
  username: string;
  first_name: string;
  last_name: string;
  email: string;
}

export interface DemoDataStatus {
  has_demo_data: boolean;
  synthetic_proceedings: { code: string; title: string; court_file_number: string }[];
  synthetic_evidence_count: number;
  real_proceedings_count: number;
  real_evidence_count: number;
}

export interface BackupRecordItem {
  id: number;
  stamp: string;
  trigger: "manual" | "scheduled" | "before_restore";
  status: "ok" | "failed";
  include_vault: boolean;
  size_bytes: number;
  sha256: string;
  filename: string;
  detail: string;
  available: boolean;
  created_at: string;
  created_by: string | null;
}

export interface BackupsOverview {
  schedule: {
    enabled: boolean;
    frequency: "6h" | "daily" | "weekly";
    retention_count: number;
    backup_dir: string;
    next_run: string | null;
    updated_at: string | null;
  };
  backups: BackupRecordItem[];
  drives: {
    id: number;
    label: string;
    status: "online" | "offline" | "read_only";
    status_label: string;
    blob_count: number;
    blob_bytes: number;
  }[];
  storage_dir: string;
  default_storage_dir: string;
  free_gb: number | null;
}

const SECTIONS = [
  "account", "backups", "storage", "sync", "share", "general",
  "ai-providers", "ai-agents", "mcp-tokens", "speech", "meaning-search", "chat-languages",
  "numbering", "mail-accounts", "correspondence-receipt", "demo-data",
  "diagnostics", "activity",
] as const;

export type SectionKey = (typeof SECTIONS)[number];

/** The section an address names (`?section=` or `/settings/:section`), with the two old names still understood. */
export function parseSection(raw: string | null | undefined): SectionKey {
  if (raw === "ai") return "ai-providers";
  if (raw === "updates") return "general";
  return SECTIONS.find((s) => s === raw) ?? "demo-data";
}
