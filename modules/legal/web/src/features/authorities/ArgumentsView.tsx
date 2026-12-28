import type { UseQueryResult } from "@tanstack/react-query";
import { Alert, Skeleton } from "antd";
import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { RecordTable } from "@caseorg/ui/lists/RecordTable";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { authorityUrl, claimUrl, readerUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { EmptyState, PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import type { ArgumentRow } from "../claims/legalApi";
import { RoleChip, SideMark } from "./caseLawParts";

const status = (s: string) => (s === "final" ? "Final" : "Draft");

function Side({ arg }: { arg: ArgumentRow }) {
  return <span className="u5-flag"><SideMark side={arg.side} />{arg.side_label}</span>;
}

/** Every argument in the case (Case law, ?tab=arguments). */
export function ArgumentsTable({ code, args, argId, onSelect }: {
  code: string;
  args: UseQueryResult<ArgumentRow[]>;
  argId?: number;
  onSelect: (id: number) => void;
}) {
  if (args.isPending) return <div className="au-pad"><Skeleton active /></div>;
  if (args.isError) return <div className="au-pad"><Alert type="error" title="Could not load arguments" description={args.error.message} /></div>;
  return (
    <div className="au-scroll">
      <RecordTable<ArgumentRow>
        listName="arguments"
        isSelected={(r) => r.id === argId}
        fields={{
          Allegation: (r) => [r.claim, r.claim_title].join(" "), Side: (r) => r.side_label, Status: (r) => status(r.status),
          Evidence: (r) => r.evidence.length, Law: (r) => r.authorities.length,
        }}
        className="au-table"
        rowKey="id"
        size="small"
        pagination={false}
        dataSource={args.data}
        locale={{ emptyText: <EmptyState title="No arguments yet">Add them from an allegation's Arguments tab.</EmptyState> }}
        rowClassName={(r) => (r.id === argId ? "au-selected" : "")}
        onRow={(r) => ({
          tabIndex: 0,
          onClick: () => onSelect(r.id),
          onKeyDown: (e) => { if (e.key === "Enter") onSelect(r.id); },
        })}
        columns={[
          { title: "Proposition", dataIndex: "title", key: "title", width: 230 },
          {
            title: "Allegation", key: "claim", width: 160,
            render: (_, x) => (
              <RefLink to={`${claimUrl(code, x.claim)}?tab=arguments`} title={`Open ${x.claim}'s arguments`}>
                <span className="id">{x.claim}</span> · {x.claim_title}
              </RefLink>
            ),
          },
          { title: "Side", key: "side", width: 100, render: (_, x) => <Side arg={x} /> },
          { title: "Status", dataIndex: "status", key: "status", width: 72, render: status },
          { title: "Evidence", key: "ev", width: 76, className: "num", align: "right", render: (_, x) => x.evidence.length },
          { title: "Law", key: "law", width: 52, className: "num", align: "right", render: (_, x) => x.authorities.length },
        ]}
      />
    </div>
  );
}

export function ArgumentDetail({ code, arg }: { code: string; arg: ArgumentRow }) {
  const claim = `${claimUrl(code, arg.claim)}?tab=arguments`;
  return (
    <>
      <ItemHead title={<>{arg.title} <RecordLinks code={code} source={`argument:${arg.id}`} /></>} status={<Side arg={arg} />}>
        <div className="au-arg-links">
          <RefLink to={claim} title={`Open ${arg.claim}'s arguments`}>Open in <span className="id">{arg.claim}</span></RefLink>
          <RefLink to={`${claimUrl(code, arg.claim)}?tab=authorities&memo=1`} title={`AI drafts a research memo for ${arg.claim}`}>
            Draft research memo (AI)
          </RefLink>
        </div>
      </ItemHead>
      <PanelSection title="Argument">
        <PropertyList>
          <Prop label="Allegation">
            <RefLink to={claim} title={`Open ${arg.claim}'s arguments`}><span className="id">{arg.claim}</span> · {arg.claim_title}</RefLink>
          </Prop>
          <Prop label="Party">{arg.party ? arg.party.name : null}</Prop>
          <Prop label="Status">{status(arg.status)}</Prop>
          <Prop label="Author">{arg.author || null}</Prop>
          <Prop label="Updated">{formatDate(arg.updated_at)}</Prop>
        </PropertyList>
      </PanelSection>
      {arg.text && <PanelSection title="Text"><div className="au-text">{arg.text}</div></PanelSection>}
      {arg.open_questions && <PanelSection title="Open questions"><div className="au-text">{arg.open_questions}</div></PanelSection>}
      <PanelSection title="Law" count={arg.authorities.length}>
        {arg.authorities.length === 0 ? <span className="muted">None cited.</span> : arg.authorities.map((u) => (
          <div key={u.id} className="au-arg-item">
            <RoleChip role={u.role}>{u.role_label}</RoleChip>
            <RefLink to={authorityUrl(code, u.authority.id)} title="Open the authority">
              <i>{u.authority.style_of_cause}</i> <span className="mono">{u.pinpoint.label}</span>
            </RefLink>
          </div>
        ))}
      </PanelSection>
      <PanelSection title="Evidence" count={arg.evidence.length}>
        {arg.evidence.length === 0 ? <span className="muted">None linked.</span> : arg.evidence.map((ev) => (
          <div key={ev.link_id} className="au-arg-item">
            <RefLink to={readerUrl(code, ev.use.label, ev.use.version, ev.use.page_start, { anchor: ev.use.anchor_id })}
              title="Open the passage in the reader">
              <span className="mono">{ev.use.label}</span>
            </RefLink>
            <span className="muted">{ev.role}{ev.note ? ` · ${ev.note}` : ""}</span>
          </div>
        ))}
      </PanelSection>
    </>
  );
}
