import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, Button } from "antd";
import { useRef } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type EvidenceRow } from "@caseorg/api-client/api";
import { newRequestId } from "@caseorg/core-web/features/evidence/importQueue";

import { AcceptedTransactions } from "./AcceptedTransactions";
import { MentionsPage } from "./MentionsPage";
import { ReferenceReview } from "./ReferenceReview";
import { RecentRuns } from "./RecentRuns";
import { StatementRun } from "./StatementRun";
import { jobsPath, post, type Job } from "./StatementReview";
import { MENTION_KINDS, STATEMENT_KINDS, supportsOperation } from "./mentionsModel";
import { FindFactsJob } from "../suggestions/FactScanPanel";

export function AnalyzeSelected({ code, rows }: { code: string; rows: EvidenceRow[] }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const keys = useRef<Record<string, { selection: string; id: string }>>({});
  const start = useMutation({
    mutationFn: async (operation: "statements" | "mentions") => {
      const sources = rows.map((r) => ({ label: r.label, version: r.version?.number }));
      const selection = JSON.stringify(sources);
      if (keys.current[operation]?.selection !== selection) {
        keys.current[operation] = { selection, id: newRequestId() };
      }
      return api<Job>(jobsPath(code), post({ sources, operation, request_id: keys.current[operation].id }));
    },
    onSuccess: (_, operation) => { void qc.invalidateQueries({ queryKey: ["documentJobs", code, operation] }); },
  });
  const canStatements = supportsOperation(rows, STATEMENT_KINDS);
  const canMentions = supportsOperation(rows, MENTION_KINDS);
  return <>
    <Button size="small" type="primary" disabled={!canStatements || start.isPending}
      loading={start.isPending && start.variables === "statements"}
      title="Analyze up to 100 PDF, CSV or XLSX statements" onClick={() => start.mutate("statements", {
        onSuccess: ({ id }) => navigate(`/c/${encodeURIComponent(code)}/analysis/documents?job=${id}`),
        onError: (error) => message.error(error.message),
      })}>Read statements</Button>
    <Button size="small" disabled={!canMentions || start.isPending}
      loading={start.isPending && start.variables === "mentions"}
      title="Find approved case names and dates in up to 100 PDF, Word, HTML, Markdown or email documents"
      onClick={() => start.mutate("mentions", {
        onSuccess: ({ id }) => navigate(`/c/${encodeURIComponent(code)}/analysis/documents?view=names&job=${id}`),
        onError: (error) => message.error(error.message),
      })}>Find names and dates</Button>
    {rows.length === 1 && <FindFactsJob code={code} row={rows[0]} />}
    <p className="ait-jobs-note">
      Statements, names and dates are read on this computer without AI. Find facts, when offered, uses local AI; its
      facts wait in Inbox → AI suggestions.
    </p>
  </>;
}

/**
 * Evidence › Found in files. ?view=accepted (also with nothing in the address), names, references and runs are the tabs;
 * ?job=<id> opens the rows of one statement run, ?view=names&job=<id> those of one name and date scan.
 */
export function DocumentsPage() {
  const { code = "" } = useParams();
  const [params] = useSearchParams();
  const view = params.get("view");
  const job = params.get("job");
  if (view === "references") return <ReferenceReview key={code} code={code} />;
  if (view === "names") return <MentionsPage key={JSON.stringify([code, job])} />;
  if (view !== "accepted" && job) return <StatementRun key={JSON.stringify([code, job])} />;
  if (view === "runs") return <RecentRuns key={code} code={code} />;
  return <AcceptedTransactions key={code} />;
}
