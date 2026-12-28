import type { QueryClient } from "@tanstack/react-query";
import type { EvidenceUse } from "./types";

/** Keep the source, the target and linked-case summaries in step after adding or removing a citation. */
export function refreshPassageLinks(qc: QueryClient, code: string, use: EvidenceUse) {
  const keys = [
    ["uses", code],
    ["evidence-uses", code],
    ["evidence-flags", code],
    ["claims", code],
    ["matrix", code],
    ["evidence-linked-cases"],
    ...(use.claim ? [["brief", code, use.claim]] : []),
  ];
  return Promise.all(keys.map((queryKey) => qc.invalidateQueries({ queryKey })));
}
