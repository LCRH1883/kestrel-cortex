import { useQuery } from "@tanstack/react-query";
import { Skeleton } from "antd";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceEmailUrl } from "@caseorg/ui/links/urls";
import { usePopTitle, type PopItem } from "@caseorg/ui/popout/popOut";
import { subject, type EvidenceEmail } from "../evidence/evidenceEmail";
import "../evidence/evidence.css";
import "../evidence/evidenceEmail.css";
import { EvidenceEmailReader } from "../evidence/EvidenceEmailReader";
import { IMPORTANCE } from "../evidence/evidenceFlags";
import { useEvidenceFlagBatch } from "../evidence/useEvidenceFlags";
import { PopProblem } from "./PopProblem";
import "./popContents.css";
import "./popPanels.css";

/**
 * An email held as evidence in a window of its own: the Message view of Evidence › Email, with its attachments and its
 * conversation. The file window shows only the file's pages, and nothing until those are prepared.
 */
export default function EvidenceEmailPop({ item: { code, id: label } }: { item: PopItem }) {
  const endpoint = `proceedings/${encodeURIComponent(code)}/evidence-emails`;
  // The Email screen's own request: it has the item's flags and the other emails of the conversation.
  const inbox = useQuery({
    queryKey: ["evidence", code, "email-inbox"],
    queryFn: ({ signal }) => api<{ count: number; results: EvidenceEmail[] }>(endpoint, { signal }),
  });
  const all = inbox.data?.results ?? [];
  const row = all.find((r) => r.label === label);
  const flags = useEvidenceFlagBatch(code, { kind: "file" }, !!row);
  const importance = flags.data?.find((f) => f.label === label)?.importance;
  usePopTitle(row && {
    label: <RefLink className="id" to={evidenceEmailUrl(code, row.label)}>{row.label}</RefLink>,
    labelText: row.label,
    title: subject(row),
  });
  if (inbox.isPending) return <Skeleton active className="pop-pad" />;
  if (!inbox.data) return <PopProblem missing={`The emails of ${code} are not available.`} error={inbox.error} onRetry={() => void inbox.refetch()} />;
  if (!row) return <PopProblem missing={`${label} is not an email held as evidence in ${code}.`} />;
  const conversation = row.thread_count > 1 ? all.filter((r) => r.thread_id === row.thread_id).reverse() : [];
  return (
    <div className="ws-inspector pop-details">
      <EvidenceEmailReader code={code} row={row} endpoint={endpoint} conversation={conversation}
        rating={importance && <span className="ev-importance-rating">{IMPORTANCE[importance]}</span>} />
    </div>
  );
}
