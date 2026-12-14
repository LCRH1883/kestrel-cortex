export type AiProfileKind =
  | "local_ollama"
  | "openai_compatible"
  | "hermes_local"
  | "openai"
  | "anthropic";

export type AiDestination = "local_ai" | "hosted_ai";

export type ReasoningEffort = "" | "low" | "medium" | "high" | "xhigh" | "max";

export interface AiProfile {
  id: number;
  name: string;
  kind: AiProfileKind;
  destination: AiDestination;
  base_url: string;
  model_id: string;
  reasoning_effort?: ReasoningEffort;
  models?: string[];
  supports_reasoning?: boolean;
  reasoning_efforts?: ReasoningEffort[];
  supports_fast?: boolean;
  fast_models?: string[];
  fast_label?: string;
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

export type AiQuestionStatus =
  | "queued"
  | "running"
  | "ok"
  | "provider_error"
  | "auth_error"
  | "no_results"
  | "cancelled";

export interface AiQuestion {
  id: number;
  proceeding: string;
  profile_id: number | null;
  profile_name: string | null;
  model_id?: string;
  reasoning_effort?: ReasoningEffort;
  fast_mode?: boolean;
  destination: AiDestination | null;
  question: string;
  answer: string;
  citations: AiCitation[];
  status: AiQuestionStatus;
  error_detail: string;
  started_at: string | null;
  finished_at: string | null;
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
  last_used_at: string | null;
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

export type ManagedAgentId = "claude" | "codex" | "gemini";
export type AgentRunStatus = "queued" | "running" | "completed" | "failed" | "cancelled" | "refused";
export type AgentEventKind = "status" | "message" | "tool_call" | "tool_result" | "proposal" | "error";
export type EnforcedBy = "os-sandbox" | "cli-flags" | "refused";

export interface AgentEnforcementCheck {
  enforced: boolean;
  enforced_by: EnforcedBy;
  detail: string;
}

export interface AgentInstallState {
  status: "idle" | "installing" | "installed" | "error";
  message: string;
  version: string | null;
}

export interface AgentAuthStatus {
  signed_in: boolean;
  method: string;
  detail: string;
}

export interface AgentLoginSession {
  status: "idle" | "pending" | "completed" | "error";
  verification_url: string | null;
  user_code: string | null;
  accepts_code: boolean;
  message: string;
}

export interface AgentRegistryEntry {
  id: ManagedAgentId;
  display_name: string;
  binary_name: string;
  provider_name: string;
  docs_url: string;
  pinned_version: string;
  env_api_key_name: string;
  models?: string[];
  supports_reasoning?: boolean;
  reasoning_efforts?: ReasoningEffort[];
  supports_fast?: boolean;
  fast_models?: string[];
  fast_label?: string;
  available: boolean;
  binary_path: string | null;
  binary_source?: "managed" | "system" | null;
  managed_installed?: boolean;
  installed_version?: string | null;
  can_install_in_app?: boolean;
  install_state?: AgentInstallState;
  has_api_key?: boolean;
  api_key_present?: boolean;
  auth?: AgentAuthStatus;
  login_session?: AgentLoginSession;
  enforcement: {
    case_tools_only: AgentEnforcementCheck;
    scratch_file_tools: AgentEnforcementCheck | null;
  };
}

export interface AgentPrivilegeOverrideSummary {
  id: number;
  proceeding: string;
  user: string;
  agent_id: ManagedAgentId | string;
  provider_name: string;
  reason: string;
  evidence_item_ids: number[];
  document_version_ids: number[];
  created_at: string;
}

export interface AgentEvent {
  id: number;
  seq: number;
  kind: AgentEventKind;
  summary: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface AgentRun {
  id: number;
  run_id: string;
  proceeding: string;
  user: string;
  agent_id: ManagedAgentId;
  model_id: string;
  reasoning_effort?: ReasoningEffort;
  fast_mode?: boolean;
  auth_method: "api_key" | "subscription";
  prompt: string;
  status: AgentRunStatus;
  allow_file_tools: boolean;
  allow_web_search: boolean;
  persist_session: boolean;
  enforced_by: string;
  cli_session_id: string;
  final_answer: string;
  error_detail: string;
  exit_code: number | null;
  timeout_s: number;
  max_turns: number;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  event_count: number;
  proposal_count?: number;
  privilege_override: AgentPrivilegeOverrideSummary | null;
  events?: AgentEvent[];
}

export type ProposalKind =
  | "claim"
  | "position"
  | "argument"
  | "evidence_use"
  | "comment"
  | "tag"
  | "draft"
  | "snippet";

export type ProposalStatus = "pending" | "accepted" | "rejected" | "expired";

export interface ProposalCitation {
  label?: string;
  version?: number | null;
  page?: number | null;
  anchor_id?: number | null;
  quote?: string;
}

export interface Proposal {
  id: number;
  proceeding: string;
  run_id: string | null;
  kind: ProposalKind;
  kind_label: string;
  status: ProposalStatus;
  title: string;
  rationale: string;
  payload: Record<string, unknown>;
  citations: ProposalCitation[];
  provider_name: string;
  model_id: string;
  created_by: string | null;
  reviewed_by: string | null;
  review_notes: string;
  created_object_type: string;
  created_object_id: string;
  reviewed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProposalListResponse {
  proposals: Proposal[];
  pending_count: number;
}

export interface ProposalAcceptResponse {
  proposal: Proposal;
  created: Record<string, unknown>;
}
