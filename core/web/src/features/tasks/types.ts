export type TaskStatus = "todo" | "in_progress" | "waiting" | "done" | "cancelled" | "not_pursued";
/** Closed statuses: done, cancelled and (analysis gaps) not pursued. */
export const CLOSED_STATUSES: TaskStatus[] = ["done", "cancelled", "not_pursued"];
export type TaskPriority = "low" | "normal" | "high" | "urgent";
export type TaskSourceKind =
  | "claim"
  | "evidence"
  | "comment"
  | "draft"
  | "correspondence"
  | "chronology"
  | "authority"
  | "snippet"
  | "analysis"
  | "manual"
  | "";

export interface Task {
  id: number;
  proceeding: string;
  title: string;
  description: string;
  status: TaskStatus;
  status_label: string;
  priority: TaskPriority;
  priority_label: string;
  due_date: string | null;
  is_overdue: boolean;
  assignee: string;
  source_kind: TaskSourceKind;
  source_label: string;
  source_url: string;
  review_sources?: { label: string; url: string }[];
  claim_local_id: string;
  evidence_label: string;
  anchor_id: number | null;
  draft_id: number | null;
  comment_id: number | null;
  correspondence_label: string;
  /** Analysis gap tasks: blank gap_type = an ordinary task. Optional so older payloads still type-check. */
  gap_type?: string;
  gap_type_label?: string;
  gap_key?: string;
  target_kind?: string;
  target_id?: number | null;
  /** Why the task is deferred (waiting) or not pursued. */
  rationale?: string;
  completed_at: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface TaskCounts {
  open: number;
  done: number;
  overdue: number;
  total: number;
}

export interface TaskListResponse {
  counts: TaskCounts;
  results: Task[];
}

export interface TaskListParams {
  status?: "open" | "all" | TaskStatus;
  priority?: TaskPriority;
  q?: string;
  source_kind?: TaskSourceKind;
  claim_local_id?: string;
  evidence_label?: string;
  draft_id?: number;
  correspondence_label?: string;
  overdue?: boolean;
  /** Analysis gap tasks only (?analysis=1). */
  analysis?: boolean;
  gap_type?: string;
}

export interface TaskCreateInput {
  title: string;
  description?: string;
  status?: TaskStatus;
  priority?: TaskPriority;
  due_date?: string | null;
  assignee?: string;
  source_kind?: TaskSourceKind;
  source_label?: string;
  source_url?: string;
  claim_local_id?: string;
  evidence_label?: string;
  anchor_id?: number | null;
  draft_id?: number | null;
  comment_id?: number | null;
  correspondence_label?: string;
}

export type TaskUpdateInput = Partial<TaskCreateInput> & { rationale?: string };

export interface TurnIntoTaskDefaults {
  title?: string;
  description?: string;
  priority?: TaskPriority;
  due_date?: string | null;
  assignee?: string;
  source_kind?: TaskSourceKind;
  source_label?: string;
  source_url?: string;
  claim_local_id?: string;
  evidence_label?: string;
  anchor_id?: number | null;
  draft_id?: number | null;
  comment_id?: number | null;
  correspondence_label?: string;
}

export const STATUS_OPTIONS: { value: TaskStatus; label: string }[] = [
  { value: "todo", label: "To do" },
  { value: "in_progress", label: "In progress" },
  { value: "waiting", label: "Waiting" },
  { value: "done", label: "Done" },
  { value: "cancelled", label: "Cancelled" },
];

/** Analysis gap tasks may also be closed as "Not pursued" (with a rationale). */
export const GAP_STATUS_OPTIONS: { value: TaskStatus; label: string }[] = [
  ...STATUS_OPTIONS,
  { value: "not_pursued", label: "Not pursued" },
];

export const PRIORITY_OPTIONS: { value: TaskPriority; label: string }[] = [
  { value: "urgent", label: "Urgent" },
  { value: "high", label: "High" },
  { value: "normal", label: "Normal" },
  { value: "low", label: "Low" },
];

export const SOURCE_FILTER_OPTIONS: { value: TaskSourceKind; label: string }[] = [
  { value: "claim", label: "Claims" },
  { value: "evidence", label: "Evidence" },
  { value: "draft", label: "Notes" },
  { value: "correspondence", label: "Correspondence" },
  { value: "comment", label: "Comments" },
  { value: "analysis", label: "Missing evidence" },
];
