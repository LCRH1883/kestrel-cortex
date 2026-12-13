import type { AgentRegistryEntry, AgentRunStatus, EnforcedBy } from "./types.ts";

export function isAgentRunInFlight(status: AgentRunStatus | undefined | null): boolean {
  return status === "queued" || status === "running";
}

export function confinementBadgeLabel(enforcedBy: EnforcedBy | string): string {
  if (enforcedBy === "os-sandbox") return "OS sandbox";
  if (enforcedBy === "cli-flags") return "CLI flags";
  return "Blocked";
}

export function runStatusLabel(status: AgentRunStatus): string {
  switch (status) {
    case "queued":
      return "Queued";
    case "running":
      return "Running";
    case "completed":
      return "Completed";
    case "failed":
      return "Failed";
    case "cancelled":
      return "Cancelled";
    case "refused":
      return "Refused";
  }
}

export function canStartAgentRun(
  agent: AgentRegistryEntry | null | undefined,
  prompt: string,
  allowFileTools: boolean,
): { ok: boolean; reason: string } {
  if (!agent) {
    return { ok: false, reason: "Select an agent first." };
  }
  if (!prompt.trim()) {
    return { ok: false, reason: "Enter a prompt before starting a run." };
  }
  if (!agent.available) {
    return { ok: false, reason: `${agent.display_name} CLI is not installed on this host.` };
  }
  const check =
    allowFileTools && agent.enforcement.scratch_file_tools
      ? agent.enforcement.scratch_file_tools
      : agent.enforcement.case_tools_only;
  if (!check.enforced) {
    return { ok: false, reason: check.detail || "Confinement is blocked on this host." };
  }
  return { ok: true, reason: "" };
}

export function validatePrivilegeOverrideInput(
  reason: string,
  evidenceItemIds: number[],
): { ok: boolean; error: string } {
  if (!reason.trim()) {
    return { ok: false, error: "A written reason is required for a per-run privilege override." };
  }
  if (evidenceItemIds.length === 0) {
    return { ok: false, error: "Select at least one evidence item to include in the override." };
  }
  return { ok: true, error: "" };
}
