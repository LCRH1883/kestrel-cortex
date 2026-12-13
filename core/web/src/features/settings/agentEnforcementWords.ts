export interface EnforcementDto {
  enforced: boolean;
  enforced_by: "os-sandbox" | "cli-flags" | "refused";
  detail: string;
}

export interface AgentEnforcementDto {
  case_tools_only: EnforcementDto;
  scratch_file_tools: EnforcementDto | null;
}

/** How a confinement is enforced, in words (never colour alone). */
export function enforcementWords(e: EnforcementDto): string {
  if (e.enforced_by === "os-sandbox") return "Enforced by an OS sandbox (Linux Landlock) and the CLI's own settings";
  if (e.enforced_by === "cli-flags") return "Enforced by the CLI's own flags";
  return "Not enforced here, so this agent will not be started";
}
