import { RecordLinks } from "../links/RecordLinks";
import { EventThings } from "../things/EventThings";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, chronologyEventUrl } from "@caseorg/ui/links/urls";
import { FilePdfOutlined, PlusOutlined, ShareAltOutlined } from "@caseorg/ui/icons";
import { Button, Dropdown } from "antd";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Proceeding } from "@caseorg/api-client/api";
import { targetHref } from "@caseorg/viewers/pdf/types";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import "./chronology.css";
import { AccountMark } from "./AccountMark";
import { dateMarkWords } from "./accountMarkWords";
import { dateText } from "./eventDates";
import { disputedText, relationState, sourceWhere, type AccountRelation, type ChronEvent, type EventAccount, type SourceRef } from "./types";

const RELATION_DOT: Record<AccountRelation, string> = {
  original: "u5-dot-core",
  corroborating: "",
  later_account: "u5-dot-later",
  competing: "u5-dot-warn",
};

const PRECISION_LABEL: Record<string, string> = {
  day: "to the day",
  month: "to the month",
  year: "to the year",
  unknown: "unknown",
};

/** Core or context, as a mark and a word. */
export function KindFlag({ event }: { event: ChronEvent }) {
  return (
    <span className="u5-flag">
      <span className={`dot ${event.kind === "core" ? "u5-dot-core" : "u5-dot-context"}`} aria-hidden />
      {event.kind === "core" ? "Core" : "Context"}
    </span>
  );
}

/** Right panel: one event with its accounts, people, allegations and related events. */
export function EventDetail({
  event,
  code,
  multiCase,
  others,
  onOpenSource,
  onAddAccount,
  onShare,
  onSelect,
  known,
  links,
}: {
  event: ChronEvent;
  code: string;
  multiCase: boolean;
  others: Proceeding[];
  onOpenSource: (src: SourceRef, inCase: string) => void;
  onAddAccount: () => void;
  onShare: (to: string) => void;
  onSelect: (id: number) => void;
  /** Event ids present in the current timeline (related events outside it are not selectable). */
  known: Set<number>;
  /** Links to the same event on other screens, shown under the buttons. */
  links?: ReactNode;
}) {
  const inCase = event.cases.includes(code);
  const shareTargets = others.filter((p) => !event.cases.includes(p.code));
  return (
    <div>
      <div className="chr-head">
        <ItemHead
          label={<span className="chr-head-date">{dateText(event.date_label)}</span>}
          meta={[
            event.precision !== "day" && event.precision !== "unknown" ? `${event.precision} precision` : "",
            event.date_text ? `worded “${event.date_text}”` : "",
          ].filter(Boolean).join(" · ") || undefined}
          title={<span className="chr-head-desc">{event.description}</span>}
          status={(event.disputed || event.archived) && <>
            {event.disputed && <StatusChip tone="warn">{disputedText(event)}</StatusChip>}
            {event.archived && <StatusChip>Archived</StatusChip>}
          </>}
          actions={inCase && <>
            <Button icon={<PlusOutlined />} onClick={onAddAccount}>Add account</Button>
            <Dropdown
              trigger={["click"]}
              disabled={shareTargets.length === 0}
              menu={{
                items: shareTargets.map((p) => ({ key: p.code, label: `Also in ${p.code} · ${p.title}` })),
                onClick: ({ key }) => onShare(key),
              }}
            >
              <Button icon={<ShareAltOutlined />} aria-label="Link event to another case">Also in…</Button>
            </Dropdown>
          </>}
        >
          {event.archived && (
            <p className="chr-archived-note" role="note">
              {event.merged_into ? `Merged into event ${event.merged_into}. Undo the merge to restore it.` : "Restore it from the list."}
            </p>
          )}
        </ItemHead>
        {(inCase || links) && (
          <div className="chr-actions">
            {links}
            {inCase && <RecordLinks code={code} source={`event:${event.id}`} links={[
              ...event.claims.map(c => ({ group: "Claims", url: claimUrl(c.case, c.claim), title: c.title, reference: c.claim })),
              ...event.relations.map(r => ({ group: "Timeline", url: chronologyEventUrl(code, r.other.id), title: r.other.description })),
            ]} />}
          </div>
        )}
      </div>

      <PanelSection title="Event">
        <PropertyList>
          <Prop label="Kind">
            <KindFlag event={event} />
          </Prop>
          <Prop label="Date">
            {dateText(event.date_label)}{" "}
            <span className="muted">({PRECISION_LABEL[event.precision] ?? event.precision})</span>
          </Prop>
          {event.claim_role_label && <Prop label="In this claim">{event.claim_role_label}</Prop>}
          <Prop label="Cases">
            <span className="chr-in-cases">
              {event.cases.map((c, i) => (
                <span key={c}>
                  {i > 0 && " "}
                  <RefLink to={chronologyEventUrl(c, event.id)}>{c}</RefLink>
                </span>
              ))}
            </span>
          </Prop>
          {!!event.tags?.length && <Prop label="Tags">{event.tags.join(", ")}</Prop>}
          {event.notes && <Prop label="Notes"><span className="chr-notes">{event.notes}</span></Prop>}
          {event.roles.length > 0 && (
            <Prop label="People">
              {event.roles.map((r) => (
                <div key={r.id}>
                  <span className="chip chip--person chr-g-chip">{r.party.name}</span> <span className="muted">{r.role_label.toLowerCase()}</span>
                </div>
              ))}
            </Prop>
          )}
          {event.claims.length > 0 && (
            <Prop label="Allegations">
              {event.claims.map((c) => (
                <div key={`${c.case}-${c.claim}`}>
                  <RefLink className="id" to={`/c/${c.case}/claims/${c.claim}?tab=chronology`} title={c.title}>
                    {multiCase || c.case !== code ? `${c.case} ` : ""}
                    {c.claim}
                  </RefLink>{" "}
                  <span className="muted">· {c.role_label}</span>
                </div>
              ))}
            </Prop>
          )}
        </PropertyList>
      </PanelSection>

      {inCase && (
        <PanelSection title="Places & things">
          <EventThings code={code} eventId={event.id} />
        </PanelSection>
      )}

      <PanelSection title="Accounts" count={event.accounts.length}>
        <div className="chr-bleed">
          {event.accounts.length === 0 && <p className="u5-hint">No accounts recorded.</p>}
          {event.accounts.map((a) => (
            <AccountRow key={a.id} a={a} code={code} multiCase={multiCase} onOpenSource={onOpenSource} />
          ))}
        </div>
      </PanelSection>

      {event.relations.length > 0 && (
        <PanelSection title="Related events" count={event.relations.length}>
          <div className="chr-bleed">
            {event.relations.map((r) => {
              const body = (
                <>
                  <span className="muted">{r.direction === "out" ? r.kind_label : `${r.kind_label} (from)`} → </span>
                  <span className="num">{dateText(r.other.date_label)}</span>: {r.other.description}
                  <div className="chr-account-meta">
                    {[relationState(r), r.explanation].filter(Boolean).join(" — ")}
                  </div>
                </>
              );
              // In this timeline: select it here. Filtered out of it: open it in the full chronology.
              return known.has(r.other.id) ? (
                <button type="button" key={`${r.id}-${r.direction}`} className="chr-rel" onClick={() => onSelect(r.other.id)}>
                  {body}
                </button>
              ) : (
                <RefLink
                  key={`${r.id}-${r.direction}`}
                  to={chronologyEventUrl(code, r.other.id)}
                  className="chr-rel chr-rel--link"
                  title="Not in this view: open it in the full chronology"
                >
                  {body}
                </RefLink>
              );
            })}
          </div>
        </PanelSection>
      )}
    </div>
  );
}

function AccountRow({
  a,
  code,
  multiCase,
  onOpenSource,
}: {
  a: EventAccount;
  code: string;
  multiCase: boolean;
  onOpenSource: (src: SourceRef, inCase: string) => void;
}) {
  const meta = [a.party?.name, a.source_text, a.recorded_on && `recorded ${formatDate(a.recorded_on)}`].filter(Boolean).join(" · ");
  const use = a.source?.use;
  return (
    <div className="chr-account">
      <div className="chr-account-line">
        <span className="u5-flag chr-relation">
          <span className={`dot ${RELATION_DOT[a.relation] ?? ""}`} aria-hidden />
          {a.relation_label}
        </span>
        <span className="num">{dateText(a.date_label)}</span>
        {a.date_text && <span className="chr-account-meta">worded “{a.date_text}”</span>}
        <AccountMark words={dateMarkWords(a.date_mark)} inline />
        {a.source && (
          <Button
            type="link"
            size="small"
            className="chr-locator"
            icon={<FilePdfOutlined />}
            aria-label={`Open ${a.source.label}, ${sourceWhere(a.source)}`}
            onClick={() => onOpenSource(a.source!, a.visible_in.includes(code) ? code : a.visible_in[0])}
          >
            {a.source.label} {sourceWhere(a.source)}
          </Button>
        )}
      </div>
      {(meta || a.this_case_only || multiCase) && (
        <div className="chr-account-meta">
          {meta}
          {a.this_case_only && <>{meta ? " · " : ""}this case only</>}
          {multiCase && a.visible_in.length > 0 && (
            <>
              {" · "}
              <span className="chr-cases">{a.visible_in.join(" ")}</span>
            </>
          )}
        </div>
      )}
      {a.wording && <div className="quote u5-quote">{a.wording}</div>}
      {use && (
        <div className="chr-account-meta chr-account-more">
          Linked to <Link to={targetHref(code, use)}>{use.target}</Link> ({use.direction})
          {use.explanation && `: ${use.explanation}`}
        </div>
      )}
      {a.notes && <div className="chr-account-meta chr-account-more">{a.notes}</div>}
    </div>
  );
}
