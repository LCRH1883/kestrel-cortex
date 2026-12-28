import { Alert } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import type { TimelineItem, TimelineLink, TimelineResponse } from "./api";

/** The recorded relations of the selection, also drawn as lines on the canvas. */
export function LinkedItems({ relations, selected, onSelect }: {
  relations: { link: TimelineLink; from: TimelineItem; to: TimelineItem }[];
  selected?: string;
  onSelect: (id: string) => void;
}) {
  if (!relations.length) return null;
  const other = (it: TimelineItem) => it.id === selected
    ? <span>this event</span>
    : <button type="button" className="tl-link" onClick={() => onSelect(it.id)}>{it.label}</button>;
  return (
    <PanelSection title="Linked on this timeline" count={relations.length}>
      <ul className="tl-linked-items" aria-label="Relationships on the timeline">
        {relations.map(({ link, from, to }) => (
          <li key={link.relation_id}>{other(from)} <span className="muted">{link.label.toLowerCase()}</span> {other(to)}</li>
        ))}
      </ul>
    </PanelSection>
  );
}

/** Conflicts in the reviewed order of events, and the order inferred from it. */
export function TimelineNotes({ code, data, byId }: {
  code: string;
  data: TimelineResponse;
  byId: Map<string, TimelineItem>;
}) {
  const label = (id: string) => byId.get(id)?.label;
  const mapUrl = (root: string) => `/c/${encodeURIComponent(code)}/analysis/map?root=${encodeURIComponent(root)}`;
  const eventUrl = (id: string) => chronologyEventUrl(code, Number(id.split(":")[1]));
  const order = data.order;
  return (
    <>
      {!!order?.conflicts.length && (
        <Alert type="warning" showIcon title="Reviewed order relationships conflict" description={
          <ul>
            {data.links.filter((link) => link.relation_id !== undefined && order.conflicts.includes(link.relation_id)).map((link) => (
              <li key={link.relation_id}>
                <RefLink to={mapUrl(link.from)}>{label(link.from)} precedes {label(link.to)}</RefLink>
              </li>
            ))}
          </ul>
        } />
      )}
      {!!order?.inferred.length && (
        <details className="an-note tl-note">
          <summary>Inferred order from reviewed relationships</summary>
          <ul>
            {order.inferred.map((link) => (
              <li key={`${link.from}:${link.to}`}>
                <RefLink to={eventUrl(link.from)}>{label(link.from)}</RefLink>
                {" precedes "}
                <RefLink to={eventUrl(link.to)}>{label(link.to)}</RefLink>
                {" · "}
                <RefLink to={mapUrl(link.from)}>Review supporting relationships</RefLink>
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}
