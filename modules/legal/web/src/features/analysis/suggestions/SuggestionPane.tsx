import { useQuery } from "@tanstack/react-query";
import { Alert, Skeleton } from "antd";
import { ApiError } from "@caseorg/api-client/api";
import { AiMark } from "@caseorg/core-web/features/ai/AiMark";
import { CheckedQuote, QuoteCheckChip } from "@caseorg/core-web/features/ai/QuoteCheckChip";
import { LinkOutlined, OrderedListOutlined, UserOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { LeftOutAll } from "@caseorg/core-web/features/ai/LeftOutAll";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate, formatDateTime } from "@caseorg/ui/time/zoneTime";
import { SuggestionChecks } from "../../suggestions/SuggestionChecks";
import { destinationWords, errorText, sgApi, sgKeys, STATUS_TONE } from "./api";
import { CitedPassages } from "./CitedPassages";
import { FactChronologyActions } from "./FactChronologyActions";
import { SuggestionReview } from "./SuggestionReview";
import { label, statusWord } from "./suggestionText";
import type { SuggestionDetail } from "./types";

export const ACCEPT_STATEMENT =
  "Accepting adds this to your private working analysis. It is not a finding and does not change who may see anything.";

/** The right panel for one link or fact: its source's words, what accepting would add, why, and the decision at the foot. */
export function SuggestionPane({ code, localId, onOpenSource }: { code: string; localId: string | null; onOpenSource: () => void }) {
  const detail = useQuery({
    queryKey: sgKeys.detail(code, localId ?? ""),
    queryFn: () => sgApi.detail(code, localId!),
    enabled: !!localId,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 1,
  });

  if (!localId)
    return <p className="empty-line">Select a suggestion to see what accepting it would add, the passages it cites and its history.</p>;
  if (detail.isPending) return <div className="sg-wait"><Skeleton active /></div>;
  if (detail.isError) return <Alert type="error" showIcon banner title={errorText(detail.error, "suggestion")} />;
  const s = detail.data;
  return (
    <div className="sg-pane" data-suggestion={s.local_id}>
      <ItemHead
        label={<Origin s={s} />}
        meta={<><span className="id">{s.local_id}</span> · {s.kind_label} · suggested {formatDate(s.created_at)}</>}
        title={s.title}
        status={(s.status !== "proposed" || s.edited) && (
          <>
            {s.status !== "proposed" && <StatusChip tone={STATUS_TONE[s.status]}>{s.status_label}</StatusChip>}
            {s.edited && <span className="sg-quiet">Edited before review</span>}
          </>
        )}
      >
        {s.accepted && (
          <p className="sg-done">
            Accepted. Added to the private working analysis as{" "}
            <RefLink to={s.accepted.href}><LinkOutlined aria-hidden /> {s.accepted.label}</RefLink>. Change or remove it there.
          </p>
        )}
        {s.status === "rejected" && <p>Rejected: nothing was added.{s.reject_reason && ` Reason: “${s.reject_reason}”`}</p>}
      </ItemHead>

      {s.problems.length > 0 && (
        <Alert className="sg-band" type="warning" showIcon
          title={s.status === "proposed" ? "This cannot be accepted while it has problems" : "Problems"}
          description={
            <ul className="sg-problems" aria-label="Problems with this suggestion">
              {s.problems.map((p, i) => <li key={i}>{p.message}</li>)}
            </ul>
          } />
      )}

      <PanelSection title="The words in the document" count={s.citations.length}>
        <CitedPassages citations={s.citations} onOpenSource={onOpenSource} />
        <LeftOutAll code={code} places={s.left_out} records={s.left_out_text} some={s.some_left_out} />
      </PanelSection>

      {s.fact && <Fact fact={s.fact} quote={s.citations[0]?.quote} words={s.citations[0]?.words} />}
      {s.kind === "proposition" && s.status === "proposed" && s.fact?.kind === "reported_event" &&
        s.fact.stance === "reported" && <FactChronologyActions key={s.local_id} code={code} s={s} />}

      <PanelSection title={s.accepted ? "What was added" : "What accepting would add"}>
        {s.preview.length === 0 ? (
          <p className="sg-quiet">No preview.</p>
        ) : (
          <PropertyList labelWidth={112}>
            {s.preview.map((row, i) => (
              <Prop key={i} label={row.label}>{row.href ? <RefLink to={row.href}>{row.value}</RefLink> : row.value}</Prop>
            ))}
          </PropertyList>
        )}
        {s.status === "proposed" && <p className="sg-quiet sg-statement">{ACCEPT_STATEMENT}</p>}
      </PanelSection>

      {(s.rationale || s.unresolved_questions.length > 0) && (
        <PanelSection title="Why">
          <p>{s.rationale || <span className="sg-quiet">No reason given.</span>}</p>
          {s.unresolved_questions.length > 0 && (
            <>
              <h3 className="sg-sub">Still open</h3>
              <ul className="sg-questions">{s.unresolved_questions.map((q, i) => <li key={i}>{q}</li>)}</ul>
            </>
          )}
        </PanelSection>
      )}

      {["proposed", "needs_sources", "unresolved"].includes(s.status) && (
        <SuggestionChecks key={s.local_id} code={code} id={`analysis:${s.local_id}`} revision={s.revision} byAi={s.origin === "ai"} folding />
      )}

      <PanelSection title="Where it came from" defaultOpen={false}>
        <PropertyList labelWidth={112}>
          <Prop label="Origin">{s.origin_label}</Prop>
          {s.provenance.rule && <Prop label="Rule">{s.provenance.rule}</Prop>}
          {s.provenance.provider_name && <Prop label="Provider">{s.provenance.provider_name}</Prop>}
          {s.provenance.model_id && <Prop label="Model">{s.provenance.model_id}</Prop>}
          {s.provenance.run_id && <Prop label="Run">{s.provenance.run_id}</Prop>}
          {s.origin === "ai" && <Prop label="Destination">{destinationWords(s.provenance.destination)}</Prop>}
          <Prop label="Created">{formatDateTime(s.created_at)}</Prop>
          {s.provenance.idempotency_key && <Prop label="Key"><code className="sg-ref">{s.provenance.idempotency_key}</code></Prop>}
        </PropertyList>
      </PanelSection>

      <PanelSection title="History" count={s.reviews.length}>
        <History s={s} />
      </PanelSection>

      <SuggestionReview key={`${s.local_id}:${s.revision}:${s.status}`} code={code} s={s} />
    </div>
  );
}

function Origin({ s }: { s: SuggestionDetail }) {
  if (s.origin === "ai") return <AiMark>AI model</AiMark>;
  return (
    <span className="chip chip--tag" title={s.origin_label}>
      {s.origin === "rule" ? <><OrderedListOutlined aria-hidden /> Rule</> : <><UserOutlined aria-hidden /> By hand or imported</>}
    </span>
  );
}

function Fact({ fact, quote, words }: { fact: NonNullable<SuggestionDetail["fact"]>; quote?: string; words?: string }) {
  const sent = fact.message_date;
  return (
    <PanelSection title="Extracted wording · not verified">
      {fact.quote_check === "matches"
        ? <p><QuoteCheckChip state="matches" scan={fact.scan} /></p>
        : fact.quote_check && <CheckedQuote quote={quote} words={words} state={fact.quote_check} scan={fact.scan} aiQuote={fact.ai_quote} />}
      <PropertyList labelWidth={112}>
        <Prop label="Reading">{label(fact.stance)}</Prop>
        {sent?.sender && <Prop label="Message sender"><bdi>{sent.sender}</bdi></Prop>}
        {sent && (
          <Prop label="Message timestamp">
            <bdi>{sent.written}</bdi>
            {sent.timezone_status && sent.timezone_status !== "ok" && <span className="sg-quiet"> · time zone or precision uncertain</span>}
          </Prop>
        )}
        {Object.entries(fact.fields).map(([field, text]) => (
          <Prop key={field} label={field === "date" ? "Stated date" : label(field)}><bdi>{text}</bdi></Prop>
        ))}
      </PropertyList>
    </PanelSection>
  );
}

function History({ s }: { s: SuggestionDetail }) {
  if (!s.reviews.length) return <p className="sg-quiet">Not reviewed yet.</p>;
  return (
    <ol className="sg-history">
      {s.reviews.map((r, i) => (
        <li key={i}>
          <strong>{r.reviewer}</strong> · {statusWord(r.from_status)} → {statusWord(r.to_status)}
          <span className="sg-quiet"> · {formatDateTime(r.created_at)}</span>
          {r.note && <div>“{r.note}”</div>}
          {Object.keys(r.changes ?? {}).length > 0 && (
            <div className="sg-quiet">
              {r.from_status === r.to_status ? "Changed" : "Changed before accepting"}: {Object.keys(r.changes).map(label).join(", ")}
            </div>
          )}
        </li>
      ))}
    </ol>
  );
}
