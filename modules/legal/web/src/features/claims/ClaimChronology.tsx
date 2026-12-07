import { RefLink } from "@caseorg/ui/links/RefLink";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import { FilePdfOutlined, PlusOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Tooltip } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import { useSourceParams } from "@caseorg/viewers/SourcePane";
import { AddAccountModal, NewEventModal } from "@caseorg/core-web/features/chronology/EventForms";
import { relationState, timelineUrl, type ChronEvent, type EventAccount, type SourceRef, type Timeline } from "@caseorg/core-web/features/chronology/types";
import { Dot, TextAction } from "./ui";

interface Props {
  code: string;
  localId: string;
  events: ChronEvent[];
  claims?: ClaimRow[];
}

/** The claim timeline: core events, then earlier and later context, then unknown dates, kept distinct. */
export function ClaimChronology({ code, localId, events, claims }: Props) {
  const src = useSourceParams();
  const [adding, setAdding] = useState(false);
  const [accountFor, setAccountFor] = useState<ChronEvent | null>(null);
  // Party choices for new accounts (this proceeding's parties and witnesses).
  const options = useQuery({
    queryKey: ["chronology", code, timelineUrl(code, { claim: localId })],
    queryFn: () => api<Timeline>(timelineUrl(code, { claim: localId })),
    enabled: !!accountFor,
  });
  const openSource = (s: SourceRef) =>
    src.open({ label: s.label, v: s.version, page: s.page_start ?? 1, anchor: s.anchor_id });

  const groups = [
    { key: "core", title: "Core events", items: events.filter((e) => e.dated && e.claim_role === "core") },
    { key: "earlier", title: "Earlier context", items: events.filter((e) => e.dated && e.claim_role === "earlier_context") },
    { key: "later", title: "Later context", items: events.filter((e) => e.dated && e.claim_role === "later_context") },
    { key: "unknown", title: "Date unknown", items: events.filter((e) => !e.dated) },
  ];

  return (
    <div>
      <div className="cl-tabbar">
        <span className="cl-hint">Later accounts and competing versions are listed under the event they describe.</span>
        <Link to={`/c/${code}/chronology?view=claim&claim=${localId}`} style={{ whiteSpace: "nowrap" }}>
          Full chronology
        </Link>
        <TextAction icon={<PlusOutlined />} onClick={() => setAdding(true)}>
          Event
        </TextAction>
      </div>
      {events.length === 0 ? (
        <div className="cl-empty">No events linked to this allegation yet.</div>
      ) : (
        groups
          .filter((g) => g.items.length > 0)
          .map((g) => (
            <section key={g.key} aria-label={`${g.title} (${g.items.length})`}>
              <div className="cl-group-h">
                {g.title} <span className="num">{g.items.length}</span>
              </div>
              {g.items.map((e) => (
                <EventRow code={code} key={e.id} event={e} onOpenSource={openSource} onAddAccount={() => setAccountFor(e)} />
              ))}
            </section>
          ))
      )}
      <NewEventModal code={code} open={adding} onClose={() => setAdding(false)} claims={claims} claim={localId} />
      <AddAccountModal
        code={code}
        event={accountFor}
        onClose={() => setAccountFor(null)}
        parties={options.data?.party_options ?? []}
      />
    </div>
  );
}

/** One event as a dense row: date, role, dispute marker, description, its accounts beneath. */
function EventRow({
  code,
  event,
  onOpenSource,
  onAddAccount,
}: {
  code: string;
  event: ChronEvent;
  onOpenSource: (s: SourceRef) => void;
  onAddAccount: () => void;
}) {
  return (
    <article id={`event-${event.id}`} className="cl-row" aria-label={`${event.date_label}: ${event.description}`}>
      <div className="cl-line">
        <span className="mono cl-strong">{event.date_label}</span>
        <span className="cl-meta">{event.claim_role_label || event.kind_label}</span>
        {event.disputed && (
          <span className="cl-stance">
            <Dot kind="warn" />
            {event.competing_count > 0
              ? `Competing version${event.competing_count > 1 ? "s" : ""}`
              : "Accounts give different dates"}
          </span>
        )}
        {event.later_account_count > 0 && (
          <span className="cl-meta">
            {event.later_account_count} later account{event.later_account_count > 1 ? "s" : ""}
          </span>
        )}
        <span className="cl-acts">
          <TextAction icon={<PlusOutlined />} onClick={onAddAccount} aria-label={`Add an account of ${event.date_label}`}>
            Account
          </TextAction>
        </span>
      </div>
      <div>{event.description}</div>
      {event.roles.length > 0 && (
        <div className="cl-meta">
          {event.roles.map((r) => `${r.party.name} (${r.role_label.toLowerCase()})`).join(" · ")}
        </div>
      )}
      {event.accounts.length > 0 && (
        <div className="cl-sub">
          {event.accounts.map((a) => (
            <AccountLine key={a.id} a={a} onOpenSource={onOpenSource} />
          ))}
        </div>
      )}
      {event.relations.length > 0 && (
        <div className="cl-sub">
          {event.relations.map((r) => (
            <div key={`${r.id}-${r.direction}`} className="cl-note">
              {r.direction === "out" ? r.kind_label : `${r.kind_label} (from)`} →{" "}
              <RefLink to={chronologyEventUrl(code, r.other.id)} title="Open this event in the chronology">
                <span className="mono">{r.other.date_label}</span>: {r.other.description}
              </RefLink>
              {` (${relationState(r)})`}
              {r.explanation && ` — ${r.explanation}`}
            </div>
          ))}
        </div>
      )}
    </article>
  );
}

function AccountLine({ a, onOpenSource }: { a: EventAccount; onOpenSource: (s: SourceRef) => void }) {
  return (
    <div style={{ display: "grid", gap: 2 }}>
      <div className="cl-line">
        <Dot kind={a.relation} />
        <span className="cl-meta">{a.relation_label}</span>
        <span className="mono">{a.date_label}</span>
        {a.differs_from_event && (
          <Tooltip title="This source dates the event differently">
            <span className="cl-stance" tabIndex={0}>
              <Dot kind="warn" />
              Different date
            </span>
          </Tooltip>
        )}
        <span className="cl-meta">
          {[a.party?.name, a.source_text, a.recorded_on && `recorded ${a.recorded_on}`, a.this_case_only && "this case only"]
            .filter(Boolean)
            .join(" · ")}
        </span>
        {a.source && (
          <span className="cl-acts">
            <TextAction icon={<FilePdfOutlined />} onClick={() => onOpenSource(a.source!)}>
              <span className="mono">
                {a.source.label} p. {a.source.page_start}
              </span>
            </TextAction>
          </span>
        )}
      </div>
      {a.wording && <div className="quote cl-q">{a.wording}</div>}
      {a.source?.use?.explanation && (
        <div className="cl-note">
          Linked to {a.source.use.target} ({a.source.use.direction}): {a.source.use.explanation}
        </div>
      )}
    </div>
  );
}
