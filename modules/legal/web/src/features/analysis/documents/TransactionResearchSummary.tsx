import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Spin } from "antd";
import { api } from "@caseorg/api-client/api";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { money } from "./money";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chronologyEventUrl, readerUrl } from "@caseorg/ui/links/urls";

interface Summary {
  source_paths?: {
    message: { source: string; version: number; attachment_locator: string };
    transaction: { id: number; source: string; version: number; page: number | null; anchor: number;
      position: string; date: string; amount: string; currency: string };
    event: { id: number; account: number };
  }[];
  source_paths_limited?: boolean;
  totals: {
    currency: string; count: number; credits: string; debits: string;
    cash_net: string; net_paid: string; net_received: string;
  }[];
  coverage: {
    source_versions: number; completed_sources: number; identified_rows: number; reviewed_rows: number;
    counted_transactions: number; complete: boolean; exceptions: Record<string, number>;
  };
}

const exceptionLabels: Record<string, string> = {
  unscanned_source: "Statement sources awaiting analysis",
  unreadable_source: "Statement sources with processing errors",
  unfinished_source: "Statement analyses still unfinished",
  stale_source: "Statement analyses needing a current reading",
  unmapped_source: "Statement sources with unmapped rows",
  rejected_row: "Rows excluded in review",
  needs_sources_row: "Rows needing source review",
  unreviewed_row: "Rows awaiting review",
  unreadable_review: "Reviewed transactions with unverifiable citations",
  conflicting_reviews: "Conflicting reviews of the same source row",
  duplicate_review: "Duplicate reviews counted once",
  duplicate_allocation: "Duplicate allocations counted once",
  unverified_allocation: "Allocations needing verification",
  overallocated_transaction: "Transactions with conflicting allocations",
};

export function TransactionResearchSummary({ code, path, filters }: { code: string; path: string; filters: URLSearchParams }) {
  const selection = new URLSearchParams(filters);
  selection.delete("before");
  const key = selection.toString();
  const query = useQuery({
    queryKey: ["transactionResearchSummary", path, key],
    queryFn: ({ signal }) => api<Summary>(path + "/summary?" + key, { signal, cache: "no-store" }),
    retry: false, gcTime: 0,
  });
  const summary = query.isError ? undefined : query.data;
  const coverage = summary?.coverage;
  return <div className="di-item">
    <h2>Research totals and coverage</h2>
    {query.isPending && <Spin />}
    {query.error && <Alert type="error" title={query.error.message}
      action={<Button onClick={() => void query.refetch()}>Refresh</Button>} />}
    {!!summary?.totals.length && <section aria-label="Reconciled transaction totals by currency">
      {summary.totals.map((row) => <PanelSection key={row.currency} title={row.currency} count={row.count}>
        <PropertyList>
          <Prop label="Credits">{money(row.credits)}</Prop><Prop label="Debits">{money(row.debits)}</Prop>
          <Prop label="Cash net">{money(row.cash_net)}</Prop><Prop label="Net paid">{money(row.net_paid)}</Prop>
          <Prop label="Net received">{money(row.net_received)}</Prop>
        </PropertyList>
      </PanelSection>)}
    </section>}
    {coverage && <>
      <p>{coverage.completed_sources} of {coverage.source_versions} statement sources analyzed.
        {" "}{coverage.reviewed_rows} of {coverage.identified_rows} identified rows reviewed.
        {" "}{coverage.counted_transactions} distinct reviewed transactions meet the filters.</p>
      {!coverage.complete && <Alert type="warning" title="Coverage is incomplete" />}
      <p>Source and row coverage follow the statement source selection. Transaction filters apply to reviewed transactions.
        {" "}Reconciled amounts include applied allocations and refunds for those transactions.</p>
      {Object.entries(coverage.exceptions).map(([reason, count]) =>
        <div key={reason}>{exceptionLabels[reason] ?? "Other coverage exceptions"} ({count})</div>)}
    </>}
    {!!summary?.source_paths?.length && <>
      <h3>Recorded paths from messages to events</h3>
      <ul>{summary.source_paths.map(({ message, transaction, event }) => <li
        key={`${message.source}:${message.version}:${message.attachment_locator}:${transaction.id}:${event.id}:${event.account}`}>
        <RefLink to={readerUrl(code, message.source, message.version)}>{message.source}</RefLink>
        {message.attachment_locator && <> · Attachment {message.attachment_locator}</>}
        {" → "}<RefLink to={readerUrl(code, transaction.source, transaction.version, transaction.page,
          { anchor: transaction.anchor })}>{transaction.currency} {transaction.amount} · {transaction.position}</RefLink>
        {" → "}<RefLink to={chronologyEventUrl(code, event.id)}>Chronology event</RefLink>
      </li>)}</ul>
    </>}
    {summary?.source_paths_limited && <p>Only the first matching recorded paths are shown. Narrow the transaction filters to inspect more.</p>}
  </div>;
}
