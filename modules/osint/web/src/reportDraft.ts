import type { QueryClient } from "@tanstack/react-query";
import type { Session } from "./data";

// Kept in this tab's investigation cache, which is cleared when the session changes.
export interface ReportDraft {
  draft?: string; revision?: number; dirty?: boolean;
  title?: string;
  summary?: string;
  template?: "standard" | "chronology" | "illustrated";
  findings: number[];
  comparison?: string;
}
export const emptyDraft: ReportDraft = { findings: [] };
export const MAX_REPORT_FINDINGS = 40;
export function reportDraftKey(client: QueryClient, id: number) {
  return ["investigations", id, "report-draft", client.getQueryData<Session>(["session"])?.username] as const;
}

export function includeArchiveChanges(client: QueryClient, id: number, findingIds: number[], comparison: string) {
  const key = reportDraftKey(client, id);
  const draft = client.getQueryData<ReportDraft>(key) ?? emptyDraft;
  const findings = [...new Set([...draft.findings, ...findingIds])];
  if (findings.length > MAX_REPORT_FINDINGS) return false;
  client.setQueryData<ReportDraft>(key, { ...draft, findings, comparison, dirty: true });
  return true;
}
