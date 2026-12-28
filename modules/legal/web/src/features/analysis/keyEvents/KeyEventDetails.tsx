import { Alert, Popover, Skeleton } from "antd";
import { Fragment } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { propositionUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { ListRow, PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import type { KeyEventDetail, KeyEventsResponse } from "../insights/types";
import { analysisHref } from "../selection";
import { betweennessText, bridgesText, disputeText, MEANING, sourcesText } from "./format";
import { IssueCoverage } from "./KeyEventsTable";
import { ReviewForm } from "./ReviewForm";
import { appPath, PriorityMark } from "./ui";

interface Props {
  code: string;
  detail?: KeyEventDetail;
  loading: boolean;
  error?: Error | null;
  list?: KeyEventsResponse;
  compare: string[];
  mode: "union" | "strict";
  onSelect: (id: number) => void;
}

/** Right panel "Details": the selected event's indicators (each with its plain meaning), its linked events, and the
 * user's priority review, which is stored and shown apart from every indicator. */
export function KeyEventDetails({ code, detail, loading, error, list, compare, mode, onSelect }: Props) {
  if (error) {
    const msg = error instanceof ApiError && error.status === 404 ? "This event is not visible in this case." : error.message;
    return <Alert type="error" showIcon banner title={msg} />;
  }
  if (loading) return <div className="u5-pad"><Skeleton active /></div>;
  if (!detail) {
    return (
      <>
        <p className="u5-hint">Select an event to see what the record shows about it, the events it is joined to, and your priority.</p>
        {list && <PanelSection title="How to read this page"><HowToRead list={list} /></PanelSection>}
        {!!list?.incident_reviews.length && (
          <PanelSection title="Incident priorities" count={list.incident_reviews.length}>
            <div className="ke-inc-reviews">
              {list.incident_reviews.map((r) => (
                <div key={r.id}>
                  {r.target.kind === "incident" && (
                    <RefLink to={analysisHref(code, "incidents", { compare, mode, incident: r.target.local_id })}>
                      <span className="id">{r.target.local_id}</span>
                    </RefLink>
                  )}{" "}
                  <PriorityMark priority={r.priority} />
                  {r.explanation && <div className="an-note">{r.explanation}</div>}
                </div>
              ))}
            </div>
          </PanelSection>
        )}
      </>
    );
  }
  const m = detail.metrics;
  const src = sourcesText(m.sources);
  const ctx = { compare, mode };
  return (
    <div className="ke-details">
      {list && (
        <div className="ke-how">
          <Popover trigger="click" placement="bottomLeft" content={<div className="tl-how"><HowToRead list={list} /></div>}>
            <button type="button" className="tl-link">How to read this page</button>
          </Popover>
        </div>
      )}
      <ItemHead
        title={detail.event.description}
        meta={<>
          {detail.event.date_label ? dateText(detail.event.date_label) : "Date unknown"}
          {detail.event.cases.length > 1 && <> · <span className="mono">{detail.event.cases.join(" · ")}</span></>}
        </>}
        status={detail.event.disputed && <StatusChip tone="warn">Disputed</StatusChip>}
        actions={<>
          <Link className="an-present" to={appPath(detail.map_href)}>Open on the map</Link>
          <Link className="an-present" to={appPath(detail.timeline_href)}>Open on the timeline</Link>
        </>}
      >
        {detail.incidents.map((i) => (
          <div key={i.local_id} className="ke-incident">
            <RefLink to={analysisHref(code, "incidents", { ...ctx, incident: i.local_id })}>
              <span className="id">{i.local_id}</span>
            </RefLink>{" "}
            {i.label}
          </div>
        ))}
        <p className="ke-explain" data-testid="ke-explanation">{detail.explanation}</p>
      </ItemHead>

      <PanelSection title="Your priority">
        <ReviewForm
          key={`${detail.event.id}-${detail.review?.id ?? "new"}-${detail.review?.revision ?? 0}`}
          code={code}
          eventId={detail.event.id}
          review={detail.review}
          directClaims={m.issue_coverage.direct_claims}
        />
      </PanelSection>

      <PanelSection title="What the record shows">
        <div className="an-pad">
          <p className="an-note">Separate facts about the links. None is a measure of importance or truth.</p>
          <PropertyList labelWidth={120}>
            <Indicator label="Claims it touches" meaning={MEANING.issue_coverage}>
              <IssueCoverage code={code} m={m} />
              {m.issue_coverage.direct_elements.length > 0 && (
                <span className="ke-sub">
                  {m.issue_coverage.direct_elements.map((e) => `${e.claim} ${e.label}`).join("; ")}
                </span>
              )}
              {!!m.issue_coverage.claim_level?.length && (
                <span className="ke-sub" data-testid="ke-claim-level">
                  Claim-level links with no element (not counted as elements):{" "}
                  {m.issue_coverage.claim_level.map((x, i) => (
                    <Fragment key={x.claim}>
                      {i > 0 && "; "}
                      {x.claim} through{" "}
                      {x.propositions.map((p, j) => (
                        <Fragment key={p}>
                          {j > 0 && ", "}
                          <RefLink to={propositionUrl(code, p)}>
                            <span className="id">{p}</span>
                          </RefLink>
                        </Fragment>
                      ))}
                    </Fragment>
                  ))}
                </span>
              )}
            </Indicator>
            <Indicator label="Connected events" meaning={MEANING.degree}>
              {m.degree}
            </Indicator>
            <Indicator label="Between other events" meaning={MEANING.betweenness}>
              {betweennessText(m.betweenness)}
            </Indicator>
            <Indicator label="Joins separate parts" meaning={MEANING.articulation}>
              {m.articulation ? "Yes, an articulation point" : "No"}
            </Indicator>
            <Indicator label="Connected part" meaning={MEANING.component}>
              {`Part ${m.component.id} · ${m.component.size} ${m.component.size === 1 ? "event" : "events"}`}
            </Indicator>
            <Indicator label="Incidents joined" meaning={MEANING.bridges}>
              {bridgesText(m) || "None"}
            </Indicator>
            <Indicator label="Sources" meaning={MEANING.sources}>
              {src.main}
              {src.sub && <span className="ke-sub">{src.sub}</span>}
            </Indicator>
            <Indicator label="In dispute" meaning={MEANING.dispute}>
              {disputeText(m)}
            </Indicator>
            <Indicator label="Cases" meaning={MEANING.cross_case}>
              {m.cross_case.cases.join(" · ") || "—"}
            </Indicator>
          </PropertyList>
        </div>
      </PanelSection>

      <PanelSection title="Gaps" count={m.gaps.length}>
        {m.gaps.length === 0 ? (
          <div className="an-pad an-none">No gaps listed for this event.</div>
        ) : (
          <ul className="an-pad an-gaps">
            {m.gaps.map((g) => (
              <li key={g.code}>
                <span className="dot warn" aria-hidden />
                <span>{g.message}</span>
              </li>
            ))}
          </ul>
        )}
        <div className="an-pad">
          <Link to={analysisHref(code, "gaps", ctx)}>Open the gaps list</Link>
        </div>
      </PanelSection>

      <PanelSection title="Joined events" count={detail.neighbours.length}>
        {detail.neighbours.length === 0 && <div className="an-pad an-none">Not joined to another event in this projection.</div>}
        <div className="ke-neigh">
          {detail.neighbours.map((n) => (
            <ListRow
              key={n.event.id}
              title={n.event.description}
              meta={dateText(n.event.date_label)}
              secondary={n.links.map((l) => `${l.label}${l.edge_ids.length > 1 ? ` (${l.edge_ids.length} links)` : ""}`).join(" · ")}
              onClick={() => onSelect(n.event.id)}
            />
          ))}
        </div>
      </PanelSection>
    </div>
  );
}

function Indicator({ label, meaning, children }: { label: string; meaning: string; children: React.ReactNode }) {
  return (
    <Prop label={label}>
      <span className="ke-ind">
        <span>{children}</span>
        <span className="ke-sub ke-ind-meaning">{meaning}</span>
      </span>
    </Prop>
  );
}

/** What the numbers count, what they leave out, and what they are not. */
function HowToRead({ list }: { list: KeyEventsResponse }) {
  const parallel = list.projection.collapsed_parallel;
  return (
    <section className="ke-meaning" aria-labelledby="ke-meaning-h">
      <h2 id="ke-meaning-h">What these indicators mean</h2>
      <p>{list.projection.description}</p>
      <ul>
        {[...list.limits, ...list.projection.excluded].map((l, i) => <li key={i}>{l}</li>)}
        {parallel > 0 && <li>{parallel} parallel {parallel === 1 ? "link is" : "links are"} counted once.</li>}
        <li>Ties are ordered by date. Indicators are never added together.</li>
      </ul>
    </section>
  );
}
