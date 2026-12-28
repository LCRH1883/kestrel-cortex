import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { useAiHere } from "@caseorg/core-web/features/ai/aiHere";
import type { MessageDetail } from "@caseorg/core-web/features/correspondence/types";
import { ProposalJob } from "../analysis/suggestions/ProposalJob";
import type { SuggestionRun } from "../analysis/suggestions/types";
import { deadlineTarget, emailSelection, findDeadlinesWords, isItemLabel } from "./deadlineJobWords";

/**
 * AI view job: AI reads one email or letter (with its attachments), or the case's newest messages, and suggests the
 * court dates and deadlines in them, each with the exact words it came from. They wait in Inbox → AI suggestions;
 * accepting one adds it to the Court timeline, linked to the email.
 */
export function FindDeadlinesJob({ code, label }: { code: string; label?: string }) {
  const target = deadlineTarget(label);
  const what = target === "newest" ? "the newest emails and letters in this case" : `${target} and its attachments`;
  return (
    <ProposalJob
      code={code}
      kind="deadlines"
      id={target}
      start={(profileId, instructions) =>
        api<SuggestionRun>(`proceedings/${encodeURIComponent(code)}/court-dates/find`, {
          method: "POST",
          body: JSON.stringify({ label: target === "newest" ? undefined : target, profile_id: profileId, instructions }),
        })
      }
      button={findDeadlinesWords(target)}
      explain={<>AI reads {what} and suggests court dates and deadlines, each with the exact words it came from.</>}
      noun={["deadline", "deadlines"]}
      inboxKind="Deadline or court date"
      needs="Finding deadlines"
    />
  );
}

/**
 * On the case's Correspondence screen: offer Find deadlines in the AI view, for the open email or letter and for
 * the newest messages. An open email (with its attachments) is also what a question or Summarise in the AI view
 * is about.
 */
export function CorrespondenceDeadlineJobs() {
  const { code = "", label } = useParams();
  const open = isItemLabel(label) ? label : undefined;
  // The same query as the open message (MessageDetail's useMessage), so no extra request.
  const message = useQuery({
    queryKey: ["correspondence", code, open],
    queryFn: () => api<MessageDetail>(`proceedings/${code}/correspondence/${open}`),
    enabled: !!code && !!open,
  });
  const attached = (message.data?.attachments ?? []).filter((a) => a.role === "attachment").map((a) => a.label);
  const selection = open ? emailSelection(open, attached) : undefined;
  useAiHere(
    code
      ? {
          selection,
          jobsTitle: open ? `For ${open}` : "For this case's correspondence",
          jobs: (
            <>
              {open && <FindDeadlinesJob code={code} label={open} />}
              <FindDeadlinesJob code={code} />
              <p className="ait-jobs-note">What is found waits in Inbox → AI suggestions. Nothing changes until you accept it.</p>
            </>
          ),
        }
      : null,
    [code, open, selection?.labels.join(" ")],
  );
  return null;
}
