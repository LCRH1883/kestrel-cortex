import { shownWords } from "@caseorg/viewers/pdf/cite";
import { FilePdfOutlined } from "@caseorg/ui/icons";
import { Fragment } from "react";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { sourceWhere } from "@caseorg/core-web/features/chronology/types";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import {
  SECTIONS,
  type IncidentDetail,
  type IncidentSource,
  type IncidentSummary,
  type MemberRow,
  type SectionKey,
} from "./api";
import { IncidentHead } from "./IncidentHead";
import { Relations } from "./IncidentRelations";
import type { FormContext } from "./MemberForms";
import { MemberRowView } from "./MemberRow";

interface Props {
  detail: IncidentDetail;
  sections: Record<SectionKey, MemberRow[]>;
  span: string | null;
  incidents: IncidentSummary[];
  ctx: FormContext;
  selectedEvent?: number;
  multiCase: boolean;
  onSelectEvent: (id: number) => void;
  onOpenSource: (s: IncidentSource) => void;
  onReload: () => void;
}

/** Open when the page opens; the others say what they hold on their line. */
const MAIN = new Set<SectionKey>(["before", "during", "after"]);

/** Centre: the incident in order (before, during, after), then the rest in sections that open. */
export function IncidentSummaryView(props: Props) {
  const { detail, sections, ctx } = props;
  const memberIds = ctx.memberEventIds;
  const eventLabel = (id: number) => {
    for (const k of SECTIONS) {
      const row = sections[k.key].find((r) => r.event.id === id);
      if (row) return dateText(row.event.date_label);
    }
    return `event ${id}`;
  };
  const claimHref = (id: string) => `/c/${ctx.code}/claims/${encodeURIComponent(id)}?tab=chronology`;
  const holds = (key: SectionKey) => sections[key].some((r) => r.event.id === props.selectedEvent);
  return (
    <div className="inc-summary">
      <IncidentHead detail={detail} span={props.span} eventCount={memberIds.size} incidents={props.incidents} ctx={ctx} onReload={props.onReload} />

      {SECTIONS.map((s) => (
        <PanelSection
          key={`${s.key}-${holds(s.key)}`}
          title={s.title}
          count={sections[s.key].length}
          defaultOpen={MAIN.has(s.key) || holds(s.key)}
          extra={!MAIN.has(s.key) && sections[s.key].length > 0 && (
            <span className="inc-digest">{sections[s.key].map((r) => r.event.description).join("; ")}</span>
          )}
        >
          {sections[s.key].length === 0 ? (
            <p className="an-pad an-none">{s.key === "undated" ? "No undated events." : "None recorded."}</p>
          ) : (
            <>
              {s.key === "after" && <p className="an-pad an-note">{s.hint}</p>}
              {sections[s.key].map((row) => (
                <MemberRowView
                  key={row.membership_id}
                  row={row}
                  ctx={ctx}
                  multiCase={props.multiCase}
                  selected={props.selectedEvent === row.event.id}
                  onSelect={() => props.onSelectEvent(row.event.id)}
                />
              ))}
            </>
          )}
        </PanelSection>
      ))}

      <PanelSection title="People" count={detail.participants?.length} defaultOpen={false}
        extra={<span className="inc-digest">{detail.participants?.map((p) => p.party.name).join(", ")}</span>}>
        {!detail.participants?.length ? (
          <p className="an-pad an-none">{detail.participants ? "No participants recorded on these events." : "Not available."}</p>
        ) : (
          <ul className="inc-plain an-pad">
            {detail.participants.map((p) => (
              <li key={p.party.id}>
                <span className="inc-strong">{p.party.name}</span>{" "}
                <span className="cl-meta">
                  {p.roles.join(", ")} · {p.events.map(eventLabel).join("; ")}
                </span>
              </li>
            ))}
          </ul>
        )}
      </PanelSection>

      <PanelSection title="Legal issues" count={detail.issues?.length} defaultOpen={false}
        extra={<span className="inc-digest">{[...new Set(detail.issues?.map((c) => c.claim))].map((id, i) => (
          <Fragment key={id}>{i > 0 && ", "}<RefLink to={claimHref(id)}><span className="id">{id}</span></RefLink></Fragment>
        ))}</span>}>
        {!detail.issues?.length ? (
          <p className="an-pad an-none">{detail.issues ? "No allegation in this case is linked to these events." : "Not available."}</p>
        ) : (
          <ul className="inc-plain an-pad">
            {detail.issues.map((c) => (
              <li key={`${c.claim}-${c.role_label}`}>
                <RefLink to={claimHref(c.claim)}><span className="id">{c.claim}</span></RefLink>{" "}
                {c.title} <span className="cl-meta">· {c.role_label} · {c.events.map(eventLabel).join("; ")}</span>
              </li>
            ))}
          </ul>
        )}
      </PanelSection>

      <PanelSection title="Sources" count={detail.sources?.length} defaultOpen={false}
        extra={<span className="inc-digest">{[...new Set(detail.sources?.map((s) => s.label))].join(", ")}</span>}>
        {!detail.sources?.length ? (
          <p className="an-pad an-none">{detail.sources ? "No source passage visible in this case." : "Not available."}</p>
        ) : (
          <div className="inc-sources">
            {detail.sources.map((s) => {
              const pages = sourceWhere(s);
              return (
                <ListRow
                  key={s.anchor_id}
                  className="inc-source-row"
                  onClick={() => props.onOpenSource(s)}
                  aria-label={`Open ${s.label} ${pages}`}
                  title={
                    <>
                      <FilePdfOutlined aria-hidden /> <span className="id">{s.label}</span> {pages}
                    </>
                  }
                  meta={`${s.accounts} ${s.accounts === 1 ? "account" : "accounts"} · ${s.events.map(eventLabel).join("; ")}`}
                  secondary={s.quote ? <span className="inc-quote">“{shownWords(s, 200)}”</span> : undefined}
                />
              );
            })}
          </div>
        )}
      </PanelSection>

      <Relations rows={detail.relations} memberIds={memberIds} onSelect={props.onSelectEvent} />
    </div>
  );
}
