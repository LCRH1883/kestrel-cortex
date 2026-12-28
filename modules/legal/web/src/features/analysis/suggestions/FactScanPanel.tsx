import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Select } from "antd";
import { useEffect, useState } from "react";
import { api, type EvidenceRow } from "@caseorg/api-client/api";
import { LeftOutAll } from "@caseorg/core-web/features/ai/LeftOutAll";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { factChronologyKey } from "../timeline/factRows";
import { sgKeys } from "./api";
import type { SuggestionRun } from "./types";

const SOURCE_KINDS = new Set(["pdf", "docx", "html", "markdown", "email", "chat", "csv", "xlsx"]);
const path = (code: string) => `proceedings/${encodeURIComponent(code)}/intelligence/facts`;
const isActive = (run: SuggestionRun) => run.status === "queued" || run.status === "running";

type Start = { label: string; version: number } | { continue_run: string };
type History = { enabled: boolean; runs: SuggestionRun[] };

export function FactScanPanel({ code, ready }: { code: string; ready: boolean }) {
  const qc = useQueryClient();
  const [label, setLabel] = useState<string>();
  const historyKey = ["fact-scans", code];
  const history = useQuery({
    queryKey: historyKey,
    queryFn: () => api<History>(path(code)),
    enabled: ready,
    refetchInterval: (q) => q.state.data?.runs.some(isActive) ? 2000 : false,
  });
  const enabled = history.data?.enabled === true;
  const sources = useQuery({
    queryKey: ["fact-scan-evidence", code],
    queryFn: () => api<EvidenceRow[]>(`proceedings/${encodeURIComponent(code)}/evidence?area=all`),
    enabled,
    select: (rows) => rows.filter((row) => row.version && SOURCE_KINDS.has(row.version.kind)),
  });
  const start = useMutation({
    mutationFn: (selection: Start) =>
      api<SuggestionRun>(path(code), { method: "POST", body: JSON.stringify(selection) }),
    onSuccess: (run) => {
      qc.setQueryData<History>(historyKey, (prev) => prev && { ...prev, runs: [run, ...prev.runs] });
      void qc.invalidateQueries({ queryKey: historyKey });
    },
  });
  const latest = history.data?.runs[0];
  const active = !!latest && isActive(latest);
  const finished = latest?.finished_at;
  useEffect(() => {
    if (finished) {
      void qc.invalidateQueries({ queryKey: sgKeys.all(code) });
      void qc.invalidateQueries({ queryKey: factChronologyKey(code) });
    }
  }, [code, finished, qc]);

  if (!enabled && !latest && !history.error) return null;
  const version = sources.data?.find((row) => row.label === label)?.version;
  const error = start.error || history.error || sources.error;
  const busy = start.isPending || active;
  return <PanelSection title="Find document facts">
    <div className="sg-find-job">
        {enabled && <>
          <p className="sg-quiet">Scan one document version with local AI. For spreadsheets, only visible literal cells are scanned. Results need review; no event is added.</p>
          <Select
            aria-label="Document for fact extraction"
            placeholder="Choose a document"
            showSearch
            optionFilterProp="label"
            value={label}
            onChange={setLabel}
            loading={sources.isPending}
            options={(sources.data ?? []).map((row) => ({ value: row.label, label: `${row.label} · ${row.title}` }))}
          />
          <Button disabled={busy || !label || !version} onClick={() => {
            if (label && version) start.mutate({ label, version: version.number });
          }}>Scan for facts</Button>
        </>}
        {active && <strong role="status">{latest?.status === "queued" ? "Fact scan queued" : "Scanning source windows"}</strong>}
        {latest?.status === "failed" && <Alert type="error" title={latest.error} />}
        {latest?.status === "done" && <>
          <span role="status">{latest.created_count} new proposals from this batch.</span>
          {latest.has_more && enabled && <Button disabled={busy}
            onClick={() => start.mutate({ continue_run: latest.run_id })}>Scan next windows</Button>}
          <RefLink to={`/c/${encodeURIComponent(code)}/analysis/timeline?show=table`}>Compare on the timeline</RefLink>
          <LeftOutAll code={code} places={latest.scope.left_out} records={latest.scope.left_out_text} some={latest.scope.some_left_out} />
        </>}
        {error && <Alert type="error" title={error.message} />}
    </div>
  </PanelSection>;
}

/**
 * AI view job in Evidence: scan the one selected document version for facts with local AI. Shown only when local
 * fact scanning is turned on and the item is a kind it reads.
 */
export function FindFactsJob({ code, row }: { code: string; row: EvidenceRow }) {
  const qc = useQueryClient();
  const historyKey = ["fact-scans", code];
  const history = useQuery({
    queryKey: historyKey,
    queryFn: () => api<History>(path(code)),
    refetchInterval: (q) => q.state.data?.runs.some(isActive) ? 2000 : false,
  });
  // The scan started here (for this item), followed until it ends.
  const [mine, setMine] = useState<string>();
  const start = useMutation({
    mutationFn: (selection: Start) => api<SuggestionRun>(path(code), { method: "POST", body: JSON.stringify(selection) }),
    onSuccess: (run) => {
      setMine(run.run_id);
      void qc.invalidateQueries({ queryKey: historyKey });
    },
  });
  const runs = history.data?.runs ?? [];
  const run = runs.find((r) => r.run_id === mine);
  const finished = run?.finished_at;
  useEffect(() => {
    if (finished) {
      void qc.invalidateQueries({ queryKey: sgKeys.all(code) });
      void qc.invalidateQueries({ queryKey: factChronologyKey(code) });
    }
  }, [code, finished, qc]);
  const version = row.version;
  if (history.data?.enabled !== true || !version || !SOURCE_KINDS.has(version.kind)) return null;
  const busy = start.isPending || runs.some(isActive);
  return <>
    <Button disabled={busy} loading={start.isPending}
      title="Local AI reads this version for dated facts; each waits for your review"
      onClick={() => start.mutate({ label: row.label, version: version.number })}>Find facts</Button>
    {run && isActive(run) && <span className="ait-jobs-note" role="status">
      {run.status === "queued" ? "Fact scan waiting to start" : "Scanning source windows…"}</span>}
    {run?.status === "failed" && <Alert type="error" title={run.error} />}
    {run?.status === "done" && <span className="ait-jobs-note" role="status">
      {run.created_count} new {run.created_count === 1 ? "fact" : "facts"} to review in{" "}
      <RefLink to={`/c/${encodeURIComponent(code)}/suggestions?from=analysis`}>the Inbox</RefLink>.
      {run.has_more && <> <Button type="link" disabled={busy}
        onClick={() => start.mutate({ continue_run: run.run_id })}>Scan next windows</Button></>}
    </span>}
    {run?.status === "done" && <LeftOutAll code={code} places={run.scope.left_out} records={run.scope.left_out_text} some={run.scope.some_left_out} />}
    {start.isError && <Alert type="error" title={start.error.message} />}
  </>;
}
