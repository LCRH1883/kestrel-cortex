import { ApiError } from "@caseorg/api-client/api";
import { App } from "antd";
import { useState } from "react";
import { draftsApi, newKey, type ChosenSource, type DraftDetail } from "../draftsApi";
import type { CitationFix, CitationRow } from "./citationWords";
import type { Citations } from "./useCitations";

/**
 * Changes the draft from the list of citations. The server works on the saved revision, so nothing can be changed while
 * there are edits it has not seen; a refusal stays with its row, in words.
 */
export function useCitationFixes(code: string, id: number, citations: Citations, options: {
  word?: boolean;
  unsaved: boolean;
  onFixed: (draft: DraftDetail) => void | Promise<void>;
}) {
  const { message } = App.useApp();
  const revision = citations.check?.revision ?? 0;
  const [busy, setBusy] = useState<string | null>(null);
  const [refused, setRefused] = useState<{ revision: number; key: string; why: string } | null>(null);
  const [choosing, choose] = useState<CitationRow | null>(null);

  async function run(row: CitationRow, action: CitationFix, source?: ChosenSource) {
    if (busy) return;
    setBusy(row.key);
    setRefused(null);
    try {
      const draft = await draftsApi.fixCitation(code, id, { revision, key: row.key, action, source, idempotency_key: newKey() });
      await options.onFixed(draft);
      message.success(options.word ? "Changed, as a tracked change you can accept or reject" : "Changed. The version before is under History");
    } catch (e) {
      // A draft that moved on is read again, so its rows are new: that is said over the page, not in the old row.
      if (e instanceof ApiError && e.status === 409) {
        message.warning(e.message);
        citations.retry();
      } else setRefused({ revision, key: row.key, why: (e as Error).message });
    } finally {
      setBusy(null);
    }
  }

  return {
    run,
    busy,
    /** Why nothing can be changed just now. */
    wait: options.unsaved || citations.stale ? "Wait for the draft to save" : null,
    refusal: (row: CitationRow) => (refused?.key === row.key && refused.revision === revision ? refused.why : null),
    /** The citation a source is being chosen for. */
    choosing,
    choose,
  };
}

export type CitationFixes = ReturnType<typeof useCitationFixes>;
