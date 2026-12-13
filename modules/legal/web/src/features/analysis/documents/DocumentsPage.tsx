import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Checkbox, Empty, Grid, Input, Select, Space, Spin } from "antd";
import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type EvidenceRow } from "@caseorg/api-client/api";
import { newRequestId } from "@caseorg/core-web/features/evidence/importQueue";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { ListRow, PanelSection, Toolbar } from "@caseorg/ui/shell/parts";

import { AcceptedTransactions } from "./AcceptedTransactions";
import { DocumentHistory } from "./DocumentHistory";
import { MentionsPage } from "./MentionsPage";
import { ReferenceReview } from "./ReferenceReview";
import { ReviewStamp } from "./ReviewStamp";
import { StatementLayout, type StatementSource } from "./StatementLayout";
import { MENTION_KINDS, STATEMENT_KINDS, supportsOperation } from "./mentionsModel";

interface Job { needs_review: boolean; id: string; state: string; sources: (StatementSource & { operation?: string })[] }
interface Cell { value: string; start?: number; address?: string; cached?: string; cache_state?: string; hidden?: boolean }
interface Row {
  id: number; block: number; label: string; version: number; locator: string; sheet: string; page: number | null;
  origin: string; anchor: number | null; status: string; cells: Cell[]; headers: string[];
  warnings: string[]; requires_check?: boolean; reviewed_at: string | null; original: Record<string, unknown> | null;
  proposal_changes?: Record<string, unknown>;
  reviewer?: string | null;
  values: { posting_date: string; balance: string; account: string; column: number | null; description: string; amount: string; date: string; direction: string; currency: string };
}
interface Page { rows: Row[]; next: number | null }
const path = (code: string) => `proceedings/${code}/intelligence/jobs`;
const post = (data: unknown) => ({ method: "POST", body: JSON.stringify(data) });

function ProposalChanges({ row }: { row: Row }) {
  const changes = Object.entries(row.proposal_changes ?? {});
  if (!changes.length || !row.original) return null;
  const show = (key: string, value: unknown) => {
    if (key === "column" && typeof value === "number") return String(value + 1);
    return value == null || value === "" ? "Blank" : String(value);
  };
  return <dl className="di-decision" aria-label="Changed proposal values">
    {changes.map(([key, next]) => <div key={key}>
      <dt>{key === "column" ? "Amount column" : key.replace("_", " ")}</dt>
      <dd><bdi>{show(key, row.original?.[key])}</bdi> → <bdi>{show(key, next)}</bdi></dd>
    </div>)}
  </dl>;
}
const active = (job?: Job) => !!job && ["queued", "running", "waiting"].includes(job.state);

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
      return api<Job>(path(code), post({ sources, operation, request_id: keys.current[operation].id }));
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
      })}>Analyze selected</Button>
    <Button size="small" disabled={!canMentions || start.isPending}
      loading={start.isPending && start.variables === "mentions"}
      title="Find approved case names and dates in up to 100 PDF, Word, HTML, Markdown or email documents"
      onClick={() => start.mutate("mentions", {
        onSuccess: ({ id }) => navigate(`/c/${encodeURIComponent(code)}/analysis/documents?view=names&job=${id}`),
        onError: (error) => message.error(error.message),
      })}>Find names and dates</Button>
  </>;
}

function sourceUrl(code: string, row: Row) {
  return readerUrl(code, row.label, row.version, row.page, { anchor: row.anchor, row: row.page ? null : row.block });
}

function Review({ code, url, row, stale, refresh }: {
  code: string; url: string; row: Row; stale: boolean; refresh: () => void;
}) {
  const [values, setValues] = useState(row.values);
  const [confirmed, confirm] = useState(false);
  const set = (next: Row["values"]) => { setValues(next); confirm(false); };
  const terminal = row.status === "accepted" || row.status === "rejected";
  const decide = useMutation({
    mutationFn: (action: "accept" | "reject" | "needs_sources") => api<Row>(url + "/results/" + row.id + "/review", post({ action, values: { ...values, confirmed } })),
    onSettled: refresh,
  });
  const disabled = stale || terminal || decide.isPending;
  const cell = values.column === null ? undefined : row.cells[values.column];
  const needsCheck = !terminal && (row.requires_check || values.amount !== row.values.amount ||
    values.column !== row.values.column || values.direction !== row.values.direction || cell?.cached !== undefined ||
    row.warnings.some((m) => m.startsWith("Possible subtotal") || m.startsWith("An earlier review")));
  return <div style={{ padding: 12, overflow: "auto", height: "100%" }}>
    <Space vertical style={{ width: "100%" }}>
      <RefLink to={sourceUrl(code, row)}>{row.label} · v{row.version} · {row.sheet || "Page " + row.page} · {row.locator}</RefLink>
      {stale && <Alert type="warning" title="A newer reading exists. Analyze the document again." />}
      {row.origin === "ocr" && <Alert type="warning" title="OCR text. Check numbers against the page." />}
      {!!row.warnings.length && <Alert type="warning" title={row.warnings.join(" ")}
        description={terminal ? <ProposalChanges row={row} /> : undefined} />}
      <PanelSection title="Source cells">
        {row.cells.map((c, i) => <ListRow key={i} selected={values.column === i}
          title={c.value || "Blank"} secondary={[c.address, row.headers[i], c.hidden && "Hidden in workbook"].filter(Boolean).join(" · ")}
          disabled={disabled || c.start == null || !c.value.trim()}
          trailing={values.column === i ? "Amount" : undefined}
          onClick={() => set({ ...values, column: i, amount: "", direction: "" })} />)}
      </PanelSection>
      {!terminal && <span className="muted">Select the amount cell above. Confirm the details against the source.</span>}
      {cell && <div style={{ overflowWrap: "anywhere" }}>Source amount <strong>{cell.value}</strong>
        {cell.cached !== undefined && <Alert type="warning" title={
          cell.cache_state === "error" ? `Formula · stored error ${cell.cached}` :
            cell.cached ? `Formula · unverified cached result ${cell.cached}` : "Formula · no stored result"
        } />}</div>}
      {row.status === "needs_sources" && <Alert type="info" title="More sources needed. Verify this row before deciding." />}
      {terminal ? <dl className="di-decision">
        {row.status === "accepted" && Object.entries(values).filter(([k, v]) => k !== "column" && v).map(([key, value]) =>
          <div key={key}><dt>{key.replace("_", " ")}</dt><dd>{String(value)}</dd></div>)}
      </dl> : <>
      <label>Date<Input type="date" disabled={disabled} value={values.date}
        onChange={(e) => set({ ...values, date: e.target.value })} /></label>
      <label>Posting date<Input type="date" disabled={disabled} value={values.posting_date}
        onChange={(e) => set({ ...values, posting_date: e.target.value })} /></label>
      <label>Description<Input disabled={disabled} value={values.description} maxLength={500}
        onChange={(e) => set({ ...values, description: e.target.value })} /></label>
      <label>Amount<Input disabled={disabled} value={values.amount} inputMode="decimal" placeholder="0.00"
        onChange={(e) => set({ ...values, amount: e.target.value })} /></label>
      <label>Currency<Input disabled={disabled} value={values.currency} maxLength={3} placeholder="CAD"
        onChange={(e) => set({ ...values, currency: e.target.value.toUpperCase() })} /></label>
      <Select aria-label="Direction" style={{ width: "100%" }} disabled={disabled} placeholder="Debit or credit"
        options={[{ value: "debit", label: "Debit" }, { value: "credit", label: "Credit" }]}
        value={values.direction || undefined} onChange={(direction: string) => set({ ...values, direction })} />
      <label>Account reference<Input maxLength={120} disabled={disabled} value={values.account}
        onChange={(e) => set({ ...values, account: e.target.value })} /></label>
      <label>Running balance<Input disabled={disabled} value={values.balance} inputMode="decimal"
        onChange={(e) => set({ ...values, balance: e.target.value })} /></label>
      </>}
      {needsCheck && <Checkbox checked={confirmed} disabled={disabled} onChange={(e) => confirm(e.target.checked)}>
        I verified this transaction, amount and direction against the source.</Checkbox>}
      {row.reviewed_at && <ReviewStamp reviewer={row.reviewer} at={row.reviewed_at} />}
      {row.original && <details>
        <summary>Original proposal</summary>
        {Object.entries(row.original).filter(([k]) => k !== "column").map(([k, v]) =>
          <div key={k}>{k.replace("_", " ")} · {String(v || "—")}</div>)}
      </details>}
      {decide.error && <Alert type="error" title={decide.error.message} />}
      {terminal ? <strong role="status">Decision · {row.status}</strong> :
        <Space wrap>
          <Button type="primary" disabled={disabled || (needsCheck && !confirmed) || cell?.start == null || !values.date || !values.direction
            || !/^[A-Z]{3}$/.test(values.currency) || !/^\d{1,16}(\.\d{1,4})?$/.test(values.amount) || Number(values.amount) <= 0}
            onClick={() => decide.mutate("accept")}>Accept transaction</Button>
          <Button disabled={disabled} onClick={() => decide.mutate("reject")}>Reject row</Button>
          {row.status === "proposed" && <Button disabled={disabled}
            onClick={() => decide.mutate("needs_sources")}>Needs more sources</Button>}
        </Space>}
    </Space>
  </div>;
}

export function DocumentsPage() {
  const { code = "" } = useParams();
  const [params] = useSearchParams();
  const view = params.get("view");
  if (view === "accepted") return <AcceptedTransactions key={code} />;
  if (view === "references") return <ReferenceReview key={code} code={code} />;
  if (view === "names") return <MentionsPage key={JSON.stringify([code, params.get("job")])} />;
  return <DocumentRuns key={JSON.stringify([code, params.get("job")])} />;
}

function DocumentRuns() {
  const { code = "" } = useParams();
  const [params, update] = useSearchParams();
  const qc = useQueryClient();
  const narrow = Grid.useBreakpoint().md === false;
  const id = params.get("job") ?? "";
  const filter = params.get("status") || "all";
  const source = params.get("source") || "";
  const sourceParam: Record<string, string> = source ? { source } : {};
  const cursor = params.get("cursor") || "0";
  const url = path(code) + "/" + encodeURIComponent(id);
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
  const open = (job: string) => update({ job });
  const left = <>
    <div className="an-pad di-nav-links">
      <RefLink to={`/c/${encodeURIComponent(code)}/analysis/documents?view=accepted`}>Accepted transactions</RefLink>
      <RefLink to={`/c/${encodeURIComponent(code)}/analysis/documents?view=names`}>Names and dates</RefLink>
      <RefLink to={`/c/${encodeURIComponent(code)}/analysis/documents?view=references`}>Referenced material</RefLink>
    </div>
    <DocumentHistory code={code} operation="statements" selected={id} onOpen={open} />
    {!!sources.length && <PanelSection title="Selected documents">
      {sources.length > 1 && <ListRow title="All documents" selected={!source} onClick={() => update({ job: id, status: filter })} />}
      {sources.map((s) => <div key={s.id} style={{ padding: "6px 12px" }}>
        {sources.length > 1 && <ListRow title={s.label + " · v" + s.version} selected={String(s.id) === source}
          onClick={() => update({ job: id, status: filter, source: String(s.id) })} />}
        <RefLink to={readerUrl(code, s.label, s.version)}>{sources.length > 1 ? "Open source" : s.label + " · v" + s.version}</RefLink>
        <div>{s.state} · {s.processed} {s.kind === "pdf" ? "page" : "row"}{s.processed === 1 ? "" : "s"}</div>
        {s.review && s.review.total > 0 && <div>
          {s.review.reviewed} of {s.review.total} {s.review.total === 1 ? "transaction" : "transactions"} reviewed
        </div>}
        {s.reason && <div>{s.reason}</div>}
        {s.state === "completed" && <StatementLayout code={code} url={url} source={s} onOpen={open} />}
        {s.balance && <div className="di-balance">
          <strong>Balance · {s.balance.status}</strong>
          {s.balance.residual && <>
            <div>Credits {s.balance.credit} · Debits {s.balance.debit}</div>
            <div>Residual {s.balance.currency} {s.balance.residual}</div>
            <div>{s.balance.accepted} accepted · {s.balance.unreviewed} pending</div>
          </>}
        </div>}
        {s.missing_periods?.map((gap) => <div key={gap.start}>No statement covers {gap.start} to {gap.end}.</div>)}
        {s.flags.map((f) => <strong key={f.label}>{f.label} </strong>)}
      </div>)}
    </PanelSection>}
  </>;
  const review = selected && <Review key={id + selected.id + selected.status} code={code} url={url} row={selected}
    stale={!!sources.find((s) => s.label === selected.label && s.version === selected.version)?.stale} refresh={refresh} />;
  const reviewOnly = narrow && !!review;
  return <Workspace id="analysis-documents" limits={{ left: { def: 235 }, right: { def: 355, min: 290 } }}
    reveal={{ right: selected?.id }}
    left={narrow ? undefined : { title: "Document intelligence", content: left }}
    right={!narrow && review ? { title: "Review transaction", content: review } : undefined}>
    <Toolbar>
      {reviewOnly ? <Button size="small" onClick={() => update({ ...sourceParam, job: id, status: filter, cursor })}>Back to rows</Button> :
        <strong>Transactions</strong>}
      {id && <span role="status">{current?.state}</span>}
      {current?.needs_review && !reviewOnly && <span>Needs review</span>}
      {active(current) && <Button size="small" disabled={control.isPending} onClick={() => control.mutate("cancel")}>Cancel</Button>}
      {sources.some((s) => s.can_retry ?? s.state === "failed") &&
        <Button size="small" disabled={control.isPending} onClick={() => control.mutate("retry")}>Retry</Button>}
      {id && !reviewOnly && <Select size="small" aria-label="Review status" value={filter}
        options={["all", "pending", "proposed", "needs_sources", "accepted", "rejected"].map((v) => ({
          value: v, label: v === "all" ? "All rows" : v === "pending" ? "Awaiting review" : v.replace("_", " ") }))}
        onChange={(status: string) => update({ ...sourceParam, job: id, status })} />}
    </Toolbar>
    <div className="an-body">
      {error && <Alert type="error" title={error.message} action={<Button size="small" onClick={() => {
        control.reset();
        if (id) void refresh();
      }}>Refresh</Button>} />}
      {reviewOnly ? review : <>
        {narrow && left}
        {!id && <Empty description="Select PDF, CSV or Excel statements in Evidence and choose Analyze selected.">
          <RefLink to={`/c/${code}/evidence`}>Open evidence</RefLink></Empty>}
        {(job.isLoading || results.isLoading) && <Spin />}
        {rows.map((r, index) => <ListRow key={r.id} withLinks id={"statement-row-" + r.id}
          onKeyDown={(event) => {
            if (narrow || !["ArrowDown", "ArrowUp"].includes(event.key)) return;
            const next = rows[index + (event.key === "ArrowDown" ? 1 : -1)];
            if (!next) return;
            event.preventDefault();
            document.getElementById("statement-row-" + next.id)?.focus();
            update({ ...sourceParam, job: id, status: filter, cursor, row: String(next.id) }, { replace: true });
          }} selected={selected?.id === r.id}
          title={r.values.description || "Review row"}
          meta={[r.values.direction, r.values.currency, r.values.amount].filter(Boolean).join(" ") || "Check amount"}
          secondary={<><RefLink to={sourceUrl(code, r)}>{r.label}</RefLink> · {r.values.date || "Check date"} · {r.locator}</>}
          trailing={r.status === "needs_sources" ? "Needs sources" : r.warnings.length ? "Check · " + r.status : r.status} onClick={() => update({ ...sourceParam, job: id, status: filter, cursor, row: String(r.id) })} />)}
        {id && !rows.length && !error && page && <Empty description={active(current)
          ? "Reading documents…" : filter !== "all" || cursor !== "0" ? "No more matching rows."
            : "No transactions found. Check for a date header and debit, credit or amount columns."} />}
        {cursor !== "0" && <Button onClick={() => update({ ...sourceParam, job: id, status: filter })}>First page</Button>}
        {page?.next && <Button onClick={() => update({ ...sourceParam, job: id, status: filter, cursor: String(page.next) })}>Next rows</Button>}
      </>}
    </div>
  </Workspace>;
}
