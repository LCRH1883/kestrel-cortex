import { LeftOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Grid, Spin } from "antd";
import { useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { EmptyState, StatusChip } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { FoundHeader } from "./FoundHeader";
import { signed } from "./money";
import { jobsPath, post, RowStatus, sourceUrl, StatementReview, type Job, type Page } from "./StatementReview";
import { SourceState, StatementSources } from "./StatementSources";

const active = (job?: Job) => !!job && ["queued", "running", "waiting"].includes(job.state);
const STATUSES = [
  { value: "all", label: "All rows" }, { value: "pending", label: "Awaiting review (all)" }, { value: "proposed", label: "To review" },
  { value: "needs_sources", label: "Needs sources" }, { value: "accepted", label: "Accepted" }, { value: "rejected", label: "Rejected" },
];

/** The rows read from the statements of one run, reviewed one at a time at the right. */
export function StatementRun() {
  const { code = "" } = useParams();
  const [params, update] = useSearchParams();
  const qc = useQueryClient();
  const narrow = Grid.useBreakpoint().md === false;
  const id = params.get("job") ?? "";
  const filter = params.get("status") || "all";
  const source = params.get("source") || "";
  const sourceParam: Record<string, string> = source ? { source } : {};
  const cursor = params.get("cursor") || "0";
  const [tab, setTab] = useState("review");
  const url = jobsPath(code) + "/" + encodeURIComponent(id);
  const job = useQuery({ queryKey: ["documentJob", code, id], queryFn: () => api<Job>(url), enabled: !!id,
    refetchInterval: (q) => q.state.status !== "error" && active(q.state.data) ? Math.min(12000, 2000 + 500 * q.state.dataUpdateCount) : false, retry: false });
  const current = job.isSuccess ? job.data : undefined;
  const isMentions = !!current && current.sources.length > 0 && current.sources.every((s) => s.operation === "mentions");
  useEffect(() => {
    if (isMentions) update({ view: "names", job: id }, { replace: true });
  }, [isMentions, id, update]);
  const results = useQuery({ queryKey: ["documentRows", code, id, filter, cursor, source],
    queryFn: () => api<Page>(url + "/results?" + new URLSearchParams({ status: filter, cursor, source })),
    enabled: !!current && !isMentions, retry: false, refetchInterval: (q) => active(current) ? Math.min(15000, 3000 + 750 * q.state.dataUpdateCount) : false });
  // A final poll can finish another document while someone is editing a row.
  // Refresh the active page in place so its form and unsaved values survive.
  const previous = useRef(current?.state);
  useEffect(() => {
    if (previous.current && current?.state && previous.current !== current.state) {
      void qc.invalidateQueries({ queryKey: ["documentRows", code, id] });
    }
    previous.current = current?.state;
  }, [qc, code, id, current?.state]);
  const refresh = () => Promise.all([
    qc.invalidateQueries({ queryKey: ["documentRows", code, id] }),
    qc.invalidateQueries({ queryKey: ["documentJob", code, id] }),
  ]);
  const control = useMutation({ mutationFn: (action: string) => api<Job>(url + "/" + action, post({})), onSuccess: refresh });
  const error = job.error || results.error || control.error;
  const page = current && results.isSuccess ? results.data : undefined;
  const rows = page?.rows ?? [];
  const selected = rows.find((r) => String(r.id) === params.get("row")) ?? (narrow ? undefined : rows[0]);
  const sources = current?.sources ?? [];
  const pick = (row: number, replace = false) => {
    setTab("review");
    update({ ...sourceParam, job: id, status: filter, cursor, row: String(row) }, { replace });
  };
  const documents = <StatementSources code={code} url={url} sources={sources} onOpen={(next) => update({ job: next })} />;
  const review = selected && <StatementReview key={id + selected.id + selected.status} code={code} url={url} row={selected}
    stale={!!sources.find((s) => s.label === selected.label && s.version === selected.version)?.stale} refresh={refresh} />;
  const reviewOnly = narrow && !!review;

  return <Workspace id="analysis-documents" limits={{ right: { def: 360, min: 300 } }} reveal={{ right: selected?.id }}
    right={!narrow && sources.length ? { label: "Transaction and documents", activeTab: review ? tab : "documents", onTabChange: setTab, tabs: [
      ...(review ? [{ key: "review", label: "Transaction", name: "Review transaction", children: review }] : []),
      { key: "documents", label: "Documents", name: "Documents in this run", children: documents },
    ] } : undefined}>
    <FoundHeader code={code} tab="runs" back={{ label: "All runs", onClick: () => update({ view: "runs" }) }} />
    {reviewOnly ? <div className="di-back"><Button size="small" type="text" icon={<LeftOutlined aria-hidden />}
      onClick={() => update({ ...sourceParam, job: id, status: filter, cursor })}>Back to rows</Button></div> :
      <FilterBar label="Transaction rows"
        fields={sources.length > 1 ? [{ key: "source", label: "Document", multiple: false,
          options: sources.map((s) => ({ value: String(s.id), label: `${s.label} · v${s.version}` })) }] : []}
        value={{ source: source ? [source] : [] }}
        onChange={(next) => update({ job: id, status: filter, ...(next.source?.[0] ? { source: next.source[0] } : {}) })}
        onClearAll={source ? () => update({ job: id, status: filter }) : undefined}
        trailing={<>
          {current && <span role="status"><SourceState state={current.state} /></span>}
          {current?.needs_review && <StatusChip tone="warn">Needs review</StatusChip>}
          {active(current) && <Button size="small" disabled={control.isPending} onClick={() => control.mutate("cancel")}>Cancel</Button>}
          {sources.some((s) => s.can_retry ?? s.state === "failed") &&
            <Button size="small" disabled={control.isPending} onClick={() => control.mutate("retry")}>Retry</Button>}
          <PickMenu label="Review status" hideLabel value={filter} options={STATUSES}
            onChange={(status) => update({ ...sourceParam, job: id, status })} />
        </>} />}
    <div className="an-body" id="found-content">
      {error && <Alert type="error" title={error.message} action={<Button size="small" onClick={() => {
        control.reset();
        void refresh();
      }}>Refresh</Button>} />}
      {reviewOnly ? review : <>
        {(job.isLoading || results.isLoading) && <Spin />}
        {!!rows.length && <table className="di-ledger" aria-label="Transaction rows">
          <thead><tr><th>Date</th><th>Description</th><th className="num">Amount</th><th className="di-aside">Source</th><th>Status</th></tr></thead>
          <tbody>{rows.map((r, index) => <tr key={r.id} className={selected?.id === r.id ? "is-selected" : undefined} onClick={() => pick(r.id)}>
            <td data-label="Date">{r.values.date ? formatDate(r.values.date, r.values.date) : "Check date"}</td>
            <td data-label="Description"><button type="button" className="di-open" id={`statement-row-${r.id}`} aria-current={selected?.id === r.id || undefined}
              onClick={(event) => { event.stopPropagation(); pick(r.id); }}
              onKeyDown={(event) => {
                if (narrow || !["ArrowDown", "ArrowUp"].includes(event.key)) return;
                const next = rows[index + (event.key === "ArrowDown" ? 1 : -1)];
                if (!next) return;
                event.preventDefault();
                document.getElementById(`statement-row-${next.id}`)?.focus();
                pick(next.id, true);
              }}>{r.values.description || "Review row"}</button></td>
            <td data-label="Amount" className="num" title={r.values.direction}>
              {r.values.amount ? `${signed(r.values.amount, r.values.direction)} ${r.values.currency}` : "Check amount"}</td>
            <td data-label="Source" className="di-aside"><RefLink to={sourceUrl(code, r)} title={r.locator}>{r.label}{r.page ? `, p. ${r.page}` : ""}</RefLink>
              {!r.page && <small>{r.locator}</small>}</td>
            <td data-label="Status"><RowStatus status={r.status} check={!!r.warnings.length} /></td>
          </tr>)}</tbody>
        </table>}
        {!rows.length && !error && page && <EmptyState title={active(current)
          ? "Reading documents…" : filter !== "all" || cursor !== "0" ? "No more matching rows" : "No transactions found"}>
          {!active(current) && filter === "all" && cursor === "0" && "Check for a date header and debit, credit or amount columns."}</EmptyState>}
        <div className="di-pages">
          {cursor !== "0" && <Button size="small" onClick={() => update({ ...sourceParam, job: id, status: filter })}>First page</Button>}
          {page?.next && <Button size="small" onClick={() => update({ ...sourceParam, job: id, status: filter, cursor: String(page.next) })}>Next rows</Button>}
        </div>
        {narrow && documents}
      </>}
    </div>
  </Workspace>;
}
