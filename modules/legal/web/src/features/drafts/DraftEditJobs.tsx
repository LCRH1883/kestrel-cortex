import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { useAiHere } from "@caseorg/core-web/features/ai/aiHere";
import { draftsApi } from "@caseorg/core-web/features/drafts/draftsApi";
import { ProposalJob } from "../analysis/suggestions/ProposalJob";
import type { SuggestionRun } from "../analysis/suggestions/types";
import { draftEditState } from "./draftEditWords";

/**
 * ✦ AI view job on a Word draft: AI reads the draft and suggests edits, each with its reason. They wait in Inbox → AI
 * suggestions; accepting adds them to the draft as tracked changes with a comment each, to accept or reject one by
 * one in the editor.
 */
export function SuggestEditsJob({ code, draft, title }: { code: string; draft: number; title: string }) {
  return (
    <ProposalJob
      code={code}
      kind="draft_edits"
      id={String(draft)}
      start={(profileId, instructions) =>
        api<SuggestionRun>(`proceedings/${encodeURIComponent(code)}/analysis/draft-edits`, {
          method: "POST",
          body: JSON.stringify({ draft, profile_id: profileId, instructions }),
        })
      }
      button="Suggest edits to this draft…"
      explain={
        <>
          AI reads “{title}” and suggests edits for clarity, grammar and consistency, each with its reason. Quotations
          from sources are left alone. Accepting adds them to the draft as tracked changes, to accept or reject one by
          one.
        </>
      }
      noun={["edit", "edits"]}
      inboxKind="Suggested edits to a draft"
      needs="Suggesting edits"
    />
  );
}

/** On an open note or draft: offer Suggest edits in the ✦ AI view (Word drafts only; otherwise say why not). */
export function DraftEditJobs() {
  const { code = "", draftId } = useParams();
  const id = Number(draftId);
  // The same query as the notes list beside the editor, so no extra request.
  const list = useQuery({ queryKey: ["drafts", code], queryFn: () => draftsApi.list(code), enabled: !!code && !!id });
  const row = list.data?.find((d) => d.id === id);
  const state = draftEditState(row);
  useAiHere(
    code && id && row
      ? {
          jobsTitle: `For “${row.title}”`,
          jobs: state.ok ? (
            <>
              <SuggestEditsJob code={code} draft={id} title={row.title} />
              <p className="ait-jobs-note">The edits wait in Inbox → AI suggestions. The draft changes only when you accept them.</p>
            </>
          ) : (
            <p className="ait-jobs-note">{state.why}</p>
          ),
        }
      : null,
    [code, id, row?.title, row?.format, row?.restricted],
  );
  return null;
}
