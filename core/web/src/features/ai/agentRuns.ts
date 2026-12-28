import type { AgentRegistryEntry, AgentRunStatus, EnforcedBy } from "./types.ts";

export function isAgentRunInFlight(status: AgentRunStatus | undefined | null): boolean {
  return status === "queued" || status === "running";
}

/** Finished or stopped. The server decides whether what the run read is still allowed. */
export function canContinueRun(status: AgentRunStatus): boolean {
  return status === "completed" || status === "failed" || status === "cancelled";
}

/** An API key is used when there is one, else the CLI's own sign-in. */
export function agentAuthMethod(agent: AgentRegistryEntry | null | undefined): "api_key" | "subscription" {
  return agent?.auth?.signed_in && !(agent.has_api_key || agent.api_key_present) ? "subscription" : "api_key";
}

export function confinementBadgeLabel(enforcedBy: EnforcedBy | string): string {
  if (enforcedBy === "os-sandbox") return "OS sandbox";
  if (enforcedBy === "cli-flags") return "CLI flags";
  return "Blocked";
}

/** How a run is held in, in plain words; the short name stays as its hint. */
export function confinementWords(enforcedBy: EnforcedBy | string): string {
  if (enforcedBy === "os-sandbox") return "Runs in a closed sandbox";
  if (enforcedBy === "cli-flags") return "Limited by the agent's own settings";
  return "Cannot be confined on this computer";
}

/** Whether an agent can be used now, with the mark that goes with it. */
export function agentReady(a: AgentRegistryEntry): { words: string; tone: "ok" | "warn" | "neutral" } {
  if (!a.available) return { words: "Not installed", tone: "neutral" };
  return a.auth?.signed_in || a.has_api_key || a.api_key_present
    ? { words: "Ready", tone: "ok" }
    : { words: "Sign in first", tone: "warn" };
}

/** The first line of a task, as the run's title. */
export function runTitle(prompt: string): string {
  const first = prompt.trim().split("\n", 1)[0].trim();
  return first.length > 90 ? `${first.slice(0, 88).trimEnd()}…` : first;
}

export const runTone = (s: AgentRunStatus): "ok" | "info" | "bad" | "neutral" =>
  s === "completed" ? "ok" : s === "cancelled" ? "neutral" : isAgentRunInFlight(s) ? "info" : "bad";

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
