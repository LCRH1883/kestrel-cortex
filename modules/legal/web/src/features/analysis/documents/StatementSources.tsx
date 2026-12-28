import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { money } from "./money";
import { StatementLayout, type StatementSource } from "./StatementLayout";

/** A document's reading state as a chip. */
export function SourceState({ state }: { state: string }) {
  const tone = state === "completed" ? "ok" : state === "failed" ? "bad" : "neutral";
  return <StatusChip tone={tone}>{state.charAt(0).toUpperCase() + state.slice(1).replace("_", " ")}</StatusChip>;
}

/** The statements of one run: how each was read, what was skipped, its balance check and its layout. */
export function StatementSources({ code, url, sources, onOpen }: {
  code: string; url: string; sources: StatementSource[]; onOpen: (job: string) => void;
}) {
  return <>{sources.map((s) => <PanelSection key={s.id} title={`${s.label} · v${s.version}`}
    extra={<RefLink to={readerUrl(code, s.label, s.version)}>Open source</RefLink>}>
    <PropertyList>
      <Prop label="Reading"><SourceState state={s.state} /></Prop>
      <Prop label="Read">{s.processed} {s.kind === "pdf" ? "page" : "row"}{s.processed === 1 ? "" : "s"}</Prop>
      {!!s.review?.total && <Prop label="Reviewed">
        {s.review.reviewed} of {s.review.total} {s.review.total === 1 ? "transaction" : "transactions"}</Prop>}
      {s.state === "completed" && s.kind !== "pdf" && s.review && s.processed > s.review.total &&
        <Prop label="Skipped">{s.processed - s.review.total}: headings, or no date or amount</Prop>}
      {s.reason && <Prop label="Reason">{s.reason}</Prop>}
      {s.balance && <Prop label="Balance"><span className="di-balance">
        <strong>{s.balance.status}</strong>
        {s.balance.residual && <>
          <span>Credits {money(s.balance.credit ?? "")} · Debits {money(s.balance.debit ?? "")}</span>
          <span>Residual {s.balance.currency} {money(s.balance.residual)}</span>
          <span>{s.balance.accepted} accepted · {s.balance.unreviewed} pending</span>
        </>}
      </span></Prop>}
      {!!s.missing_periods?.length && <Prop label="Gaps">{s.missing_periods.map((gap) =>
        <div key={gap.start}>No statement covers {formatDate(gap.start)} to {formatDate(gap.end)}.</div>)}</Prop>}
      {!!s.flags.length && <Prop label="Marks">{s.flags.map((f) => <StatusChip key={f.label}>{f.label}</StatusChip>)}</Prop>}
    </PropertyList>
    {s.state === "completed" && <div className="an-pad"><StatementLayout code={code} url={url} source={s} onOpen={onOpen} /></div>}
  </PanelSection>)}</>;
}
