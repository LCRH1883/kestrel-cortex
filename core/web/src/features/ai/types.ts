export type AiProfileKind =
  | "local_ollama"
  | "openai_compatible"
  | "hermes_local"
  | "openai"
  | "anthropic";

export type AiDestination = "local_ai" | "hosted_ai";

export interface AiProfile {
  id: number;
  name: string;
  kind: AiProfileKind;
  destination: AiDestination;
  base_url: string;
  model_id: string;
  embedding_base_url: string;
  embedding_model_id: string;
  api_key_env: string;
  has_api_key: boolean;
  enabled: boolean;
  supports_tools: boolean;
  supports_embeddings: boolean;
  timeout_s: number;
  is_default: boolean;
  created_at: string;
}

export interface ProbeResult {
  ok: boolean;
  reachable: boolean;
  supports_chat: boolean;
  supports_tools: boolean;
  supports_embeddings: boolean;
  models: string[];
  detail: string;
}

export interface AiCitation {
  anchor_id: number | null;
  label: string;
  version: number;
  page: number;
  quote: string;
}

export type AiQuestionStatus = "ok" | "provider_error" | "auth_error" | "no_results" | "cancelled";

export interface AiQuestion {
  id: number;
  proceeding: string;
  profile_id: number | null;
  profile_name: string | null;
  destination: AiDestination | null;
  question: string;
  answer: string;
  citations: AiCitation[];
  status: AiQuestionStatus;
  error_detail: string;
  created_at: string;
}

export type SnippetStatus = "candidate" | "approved" | "rejected" | "stale";
export type SnippetKind = "quote" | "summary" | "inference" | "translation" | "timeline_point";

export interface SnippetAnchor {
  anchor_id: number;
  order: number;
  label: string;
  title: string;
  version: number;
  page_start: number | null;
  page_end: number | null;
  quote: string;
}

export interface SnippetReviewRecord {
  id: number;
  reviewer: string;
  previous_status: string;
  new_status: string;
  note: string;
  created_at: string;
}

export interface Snippet {
  id: number;
  proceeding: string;
  status: SnippetStatus;
  kind: SnippetKind;
  verbatim_text: string;
  quote_sha256: string;
  explanation: string;
  topic_tags: string[];
  claim_local_id: string | null;
  anchors: SnippetAnchor[];
  idempotency_key: string;
  run_id: string;
  provider_name: string;
  model_id: string;
  created_by: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  revision: number;
  created_at: string;
  updated_at: string;
  reviews?: SnippetReviewRecord[];
}

export interface McpToken {
  id: number;
  name: string;
  proceeding: string | null;
  destination: AiDestination;
  active: boolean;
  revoked_at: string | null;
  expires_at: string | null;
  created_by: string;
  created_at: string;
  /** Present only once when newly minted. */
  token?: string;
}

export interface ReindexResult {
  proceeding: string;
  blocks_indexed: number;
  snippets_indexed: number;
  model_id: string;
}
