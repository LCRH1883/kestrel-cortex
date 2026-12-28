import { useMemo, type ReactNode } from "react";
import type { EvidenceRow } from "@caseorg/api-client/api";
import { useAiHere, useOpenAi } from "../ai/aiHere";
import { selectionTitle } from "../ai/aiTabWords";

/** The AI view asks about the ticked items, or else the open one, and offers the jobs for them. Returns how to open it. */
export function useAiForFiles(code: string, picked: EvidenceRow[], open: EvidenceRow | undefined,
  jobs?: (code: string, selected: EvidenceRow[]) => ReactNode) {
  const openAi = useOpenAi();
  const rows = useMemo(() => (picked.length ? picked : open ? [open] : []), [picked, open]);
  const key = rows.map((r) => `${r.label}@${r.version?.number ?? ""}`).join(" ");
  useAiHere(
    rows.length
      ? {
          selection: { labels: rows.map((r) => r.label), title: selectionTitle(rows.map((r) => r.label)) },
          jobsTitle: rows.length === 1 ? `For ${rows[0].label}` : `For the ${rows.length} selected items`,
          jobs: jobs?.(code, rows),
        }
      : null,
    [key, code],
  );
  return openAi;
}
