import { useMutation } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Select, Space } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { ListRow, PanelSection, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { ReviewStamp } from "./ReviewStamp";
import type { StatementSource } from "./StatementLayout";

export interface Job { needs_review: boolean; id: string; state: string; sources: (StatementSource & { operation?: string })[] }
interface Cell { value: string; start?: number; address?: string; cached?: string; cache_state?: string; hidden?: boolean }
export interface Row {
  id: number; block: number; label: string; version: number; locator: string; sheet: string; page: number | null;
  origin: string; anchor: number | null; status: string; cells: Cell[]; headers: string[];
  warnings: string[]; requires_check?: boolean; reviewed_at: string | null; original: Record<string, unknown> | null;
  proposal_changes?: Record<string, unknown>;
  reviewer?: string | null;
  values: { posting_date: string; balance: string; account: string; column: number | null; description: string; amount: string; date: string; direction: string; currency: string };
}
export interface Page { rows: Row[]; next: number | null }
export const jobsPath = (code: string) => `proceedings/${code}/intelligence/jobs`;
export const post = (data: unknown) => ({ method: "POST", body: JSON.stringify(data) });

function ProposalChanges({ row }: { row: Row }) {
  const changes = Object.entries(row.proposal_changes ?? {});
  if (!changes.length || !row.original) return null;
  const show = (key: string, value: unknown) => {
    if (key === "column" && typeof value === "number") return String(value + 1);
    if (value == null || value === "") return "Blank";
    return key === "date" || key === "posting_date" ? formatDate(String(value)) : String(value);
  };
  return <dl className="di-decision" aria-label="Changed proposal values">
    {changes.map(([key, next]) => <div key={key}>
      <dt>{key === "column" ? "Amount column" : key.replace("_", " ")}</dt>
      <dd><bdi>{show(key, row.original?.[key])}</bdi> → <bdi>{show(key, next)}</bdi></dd>
    </div>)}
  </dl>;
}
const WORDS: Record<string, string> = {
  accepted: "Accepted", rejected: "Rejected", needs_sources: "Needs sources", proposed: "To review",
};

/** A row's decision as a chip; `check` adds that the row carries a warning. */
export function RowStatus({ status, check }: { status: string; check?: boolean }) {
  const tone = status === "accepted" ? "ok" : status === "needs_sources" || check ? "warn" : "neutral";
  return <StatusChip tone={tone}>{check && status !== "needs_sources" ? "Check · " : ""}{WORDS[status] ?? status.replace("_", " ")}</StatusChip>;
}

export function sourceUrl(code: string, row: Row) {
  return readerUrl(code, row.label, row.version, row.page, { anchor: row.anchor, row: row.page ? null : row.block });
}

export function StatementReview({ code, url, row, stale, refresh }: {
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
  return <div className="di-review">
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
      {cell && <div className="di-wrap">Source amount <strong>{cell.value}</strong>
        {cell.cached !== undefined && <Alert type="warning" title={
          cell.cache_state === "error" ? `Formula · stored error ${cell.cached}` :
            cell.cached ? `Formula · unverified cached result ${cell.cached}` : "Formula · no stored result"
        } />}</div>}
      {row.status === "needs_sources" && <Alert type="info" title="More sources needed. Verify this row before deciding." />}
      {terminal ? <dl className="di-decision">
        {row.status === "accepted" && Object.entries(values).filter(([k, v]) => k !== "column" && v).map(([key, value]) =>
          <div key={key}><dt>{key.replace("_", " ")}</dt><dd>{key === "date" || key === "posting_date" ? formatDate(String(value)) : String(value)}</dd></div>)}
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
      {terminal ? <span role="status"><RowStatus status={row.status} /></span> :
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
