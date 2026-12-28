import { FilePdfOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Skeleton } from "antd";
import type { Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { EventDetail } from "@caseorg/core-web/features/chronology/EventDetail";
import { sourceWhere, type ChronEvent, type SourceRef } from "@caseorg/core-web/features/chronology/types";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { analysisHref, type AnalysisContext } from "../selection";
import { TimelineReviewLinks } from "../TimelineReviewLinks";
import type { Dimension, TimelineItem } from "./api";
import { isRelationTag, itemTags, reportedDateText, uncertainTag, whenText } from "./adapter";

interface Props {
  code: string;
  /** The event fetched for ?event= under this tab's scope (undefined while loading or on error). */
  event?: ChronEvent;
  loading: boolean;
  error?: string;
  /** The timeline item behind the selection (an event item, or the selected account item). */
  item?: TimelineItem;
  /** The event's item on this timeline, when the selection is an account. */
  eventItem?: TimelineItem;
  /** Items linked to the selection (the event's later accounts on this timeline). */
  linkedItems: TimelineItem[];
  dimension: Dimension;
  multiCase: boolean;
  others: Proceeding[];
  known: Set<number>;
  ctx: AnalysisContext;
  /** Incident local id to open in the incident workspace (the lens incident, or the event's first incident). */
  incident?: string;
  onSelectItem: (id: string) => void;
  onSelectEvent: (id: number) => void;
  onOpenSource: (src: SourceRef, inCase: string) => void;
  onAddAccount: () => void;
  onShare: (to: string) => void;
}

/** Details tab: the selected event (the chronology's own EventDetail), with the selected account explained above. */
export function TimelineInspector(p: Props) {
  if (p.item?.type === "record") {
    const item = p.item;
    return (
      <PanelSection title={item.label}>
        <div className="an-pad">
          <PropertyList>
            <Prop label="Date">{whenText(item)}</Prop>
            <Prop label="Recorded as">{item.role_label}</Prop>
          </PropertyList>
          {item.href && <RefLink to={item.href}>Open source record</RefLink>}
        </div>
      </PanelSection>
    );
  }
  if (!p.ctx.event) {
    return (
      <p className="u5-hint">
        Select an item to see its details. A later account selects the event it describes as well.
      </p>
    );
  }
  const account = p.item?.type === "account" ? p.item : undefined;
  const occurrenceDisputed = account ? account.event_disputed : p.item?.disputed;
  const event = p.event && { ...p.event, disputed: occurrenceDisputed ?? p.event.disputed };
  const accountRow = account && event?.accounts.find((a) => a.id === account.account_id);
  const tag = p.item ? uncertainTag(p.item) : null;
  // The account as the timeline gives it (its own scope), completed by the event's account row when present.
  const accSource = accountRow?.source ?? account?.source ?? null;
  const accParty = accountRow?.party ?? account?.party ?? null;
  const accVisible = accountRow?.visible_in ?? account?.cases ?? [];
  const links = (
    <>
      <RefLink to={analysisHref(p.code, "incidents", { ...p.ctx, incident: p.incident })}>Open in incident</RefLink>
      <RefLink to={analysisHref(p.code, "map", p.ctx)}>Open on map</RefLink>
      <RefLink to={chronologyEventUrl(p.code, p.ctx.event)}>Open in chronology</RefLink>
    </>
  );
  return (
    <div className="tl-inspector">
      {!event && <div className="tl-links an-pad">{links}</div>}
      {p.event?.cases.includes(p.code) && <TimelineReviewLinks code={p.code} eventId={p.event.id} />}

      {account && (
        <PanelSection title={p.dimension === "occurrence" ? "Selected later account" : "Selected statement"}>
          <div className="an-pad tl-account-box">
            <p className="tl-describes-line">
              {account.describes?.date_label ? `Event placed at ${dateText(account.describes.date_label)}` : "Describes an event"}
              {p.eventItem && p.eventItem.id !== account.id && (
                <>
                  {" · "}
                  <button type="button" className="cl-act" onClick={() => p.onSelectItem(p.eventItem!.id)}>
                    Select the event
                  </button>
                </>
              )}
            </p>
            <PropertyList>
              <Prop label={p.dimension === "reported" ? "Placed at" : "Statement date"}>
                <span className="num">{whenText(account)}</span>
              </Prop>
              <Prop label="Markers">{itemTags(account, p.dimension).filter((t, i) => !isRelationTag(account, t, i)).join(" · ") || "None"}</Prop>
              {accParty && <Prop label="Given by">{accParty.name}</Prop>}
              {(accountRow?.relation_label || account.relation_label) && (
                <Prop label="Kind">{accountRow?.relation_label || account.relation_label}</Prop>
              )}
              {(accountRow?.recorded_on || account.recorded_on) && (
                <Prop label="Statement made">{formatDate(accountRow?.recorded_on || account.recorded_on!)}</Prop>
              )}
              <Prop label="Reported occurrence">{reportedDateText(account) ?? "Date unknown"}</Prop>
            </PropertyList>
            {accountRow?.wording && <div className="quote u5-quote">{accountRow.wording}</div>}
            {accSource && (
              <Button
                type="link"
                size="small"
                className="chr-locator"
                icon={<FilePdfOutlined />}
                aria-label={`Open ${accSource.label}, ${sourceWhere(accSource)}`}
                onClick={() => p.onOpenSource(accSource, accVisible.includes(p.code) ? p.code : (accVisible[0] ?? p.code))}
              >
                {accSource.label} {sourceWhere(accSource)}
              </Button>
            )}
            <p className="an-note">
              The account is a separate record placed by when it was given. It is listed again under Accounts below.
            </p>
          </div>
        </PanelSection>
      )}

      {p.loading ? (
        <div className="u5-pad"><Skeleton active /></div>
      ) : p.error ? (
        <Alert type="info" showIcon banner title={p.error} />
      ) : event ? (
        <EventDetail
          event={event}
          links={links}
          code={p.code}
          multiCase={p.multiCase}
          others={p.others}
          known={p.known}
          onOpenSource={p.onOpenSource}
          onAddAccount={p.onAddAccount}
          onShare={p.onShare}
          onSelect={p.onSelectEvent}
        />
      ) : null}

      {p.item && !account && (tag || p.item.disputed || p.linkedItems.length > 0) && (
        <PanelSection title="On this timeline">
          <div className="an-pad">
            <PropertyList>
              <Prop label="Placed at">
                <span className="num">{whenText(p.item)}</span>
              </Prop>
              {tag && <Prop label="Date">{uncertainDateText(tag)}</Prop>}
              {p.item.disputed && <Prop label="Status"><StatusChip tone="warn">Disputed</StatusChip>
                {" "}{itemTags(p.item).filter((t) => t.startsWith("Disputed · ")).map((t) => t.slice(11)).join(", ")}</Prop>}
            </PropertyList>
            {p.linkedItems.length > 0 && (
              <div className="tl-linked-list">
                <div className="cl-meta">Later accounts of this event</div>
                {p.linkedItems.map((li) => (
                  <button key={li.id} type="button" className="chr-rel" onClick={() => p.onSelectItem(li.id)}>
                    <span className="num">{dateText(li.date_label)}</span>: {li.label}
                  </button>
                ))}
              </div>
            )}
          </div>
        </PanelSection>
      )}
    </div>
  );
}

function uncertainDateText(tag: string): string {
  if (tag === "between") return "Happened at some point in this range (an uncertainty bound, not a duration)";
  if (tag === "month") return "Known to the month only; no day is shown";
  if (tag === "year") return "Known to the year only; no day or month is shown";
  if (tag === "undated") return "No date recorded";
  return "Approximate";
}
