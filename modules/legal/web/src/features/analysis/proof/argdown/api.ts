// Argdown exchange: export the visible proof scope as Argdown text; import Argdown only as proposed suggestions.
// Endpoints: server/analysis/api_argdown.py; format and mapping: server/analysis/services/argdown.py.

import { api, ApiError, apiUrl } from "@caseorg/api-client/api";
import type { ScopeKind } from "../api";

export interface ArgdownProposed {
  /** SG id once stored; null in a preview (dry run) unless the same text was imported before. */
  local_id: string | null;
  kind: string;
  title: string;
  citations_ok: boolean;
  problems: { code: string; message: string }[];
  created: boolean;
  /** The same argument or statement was already imported (idempotency key): nothing new is proposed. */
  exists: boolean;
  line: number;
}

export interface ArgdownNotUnderstood {
  line: number;
  text: string;
  reason?: string;
}

export interface ArgdownImportResult {
  dry_run: boolean;
  proposed: ArgdownProposed[];
  not_understood: ArgdownNotUnderstood[];
  notice: string;
}

export const MAX_BYTES = 200 * 1024;

const P = (code: string) => `proceedings/${encodeURIComponent(code)}/analysis`;

/** Download `<code>-<scope>.argdown` for one proof scope (fetch + blob, so a refusal shows as a message). */
export async function downloadArgdown(code: string, scope: { kind: ScopeKind; id: string }): Promise<string> {
  const url = apiUrl(`${P(code)}/argdown?${new URLSearchParams({ [scope.kind]: scope.id })}`);
  const res = await fetch(url, { credentials: "same-origin" });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = ((await res.json()) as { detail?: string }).detail ?? detail;
    } catch {
      /* non-JSON */
    }
    throw new ApiError(res.status, detail);
  }
  const blob = await res.blob();
  const match = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "");
  const filename = match?.[1] ?? `${code}-${scope.kind}-${scope.id}.argdown`;
  const href = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = href;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(href), 1000);
  return filename;
}

export function importArgdown(code: string, text: string, dryRun: boolean): Promise<ArgdownImportResult> {
  return api<ArgdownImportResult>(`${P(code)}/argdown/import`, {
    method: "POST",
    body: JSON.stringify({ text, dry_run: dryRun }),
  });
}
