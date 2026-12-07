import { api } from "@caseorg/api-client/api";
import type { Task, TaskCreateInput, TaskListParams, TaskListResponse, TaskUpdateInput } from "./types";

export function listTasks(code: string, params: TaskListParams = {}): Promise<TaskListResponse> {
  const qs = new URLSearchParams();
  if (params.status) qs.set("status", params.status);
  if (params.priority) qs.set("priority", params.priority);
  if (params.q?.trim()) qs.set("q", params.q.trim());
  if (params.source_kind) qs.set("source_kind", params.source_kind);
  if (params.claim_local_id) qs.set("claim_local_id", params.claim_local_id);
  if (params.evidence_label) qs.set("evidence_label", params.evidence_label);
  if (params.draft_id !== undefined) qs.set("draft_id", String(params.draft_id));
  if (params.correspondence_label) qs.set("correspondence_label", params.correspondence_label);
  if (params.overdue) qs.set("overdue", "1");
  if (params.analysis) qs.set("analysis", "1");
  if (params.gap_type) qs.set("gap_type", params.gap_type);
  const query = qs.toString();
  return api<TaskListResponse>(`proceedings/${encodeURIComponent(code)}/tasks${query ? `?${query}` : ""}`);
}

export function getTask(code: string, taskId: number): Promise<Task> {
  return api<Task>(`proceedings/${encodeURIComponent(code)}/tasks/${taskId}`);
}

export function createTask(code: string, payload: TaskCreateInput): Promise<Task> {
  return api<Task>(`proceedings/${encodeURIComponent(code)}/tasks`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateTask(code: string, taskId: number, payload: TaskUpdateInput): Promise<Task> {
  return api<Task>(`proceedings/${encodeURIComponent(code)}/tasks/${taskId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteTask(code: string, taskId: number): Promise<{ deleted: number }> {
  return api<{ deleted: number }>(`proceedings/${encodeURIComponent(code)}/tasks/${taskId}`, {
    method: "DELETE",
  });
}
