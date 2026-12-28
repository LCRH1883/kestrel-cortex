import { passageText } from "@caseorg/viewers/pdf/cite";
import { useQuery } from "@tanstack/react-query";
import { Button, Skeleton } from "antd";
import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { itemInLinkedKey, linkedCasesApi, type SharedEvidenceRow, type SharedUses } from "@caseorg/api-client/linkedCases";
import { DirectionDot } from "@caseorg/core-web/features/evidence/StatusDot";
import { fileTag } from "@caseorg/core-web/features/evidence/kinds";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl, readerUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { sourceUses, readerHref } from "@caseorg/viewers/pdf/types";
import { targetUrl } from "./SharedEvidence";
import { useWords, whereThere } from "./sharedWords";

/** One item both cases have: how each uses it, in its own words. Read-only for the other case. */
export function SharedEvidencePanel({ code, other, linkId, row, onLinkDetails }: {
  code: string;
  other: string;
  linkId: number;
  row: SharedEvidenceRow;
  onLinkDetails: () => void;
}) {
  const navigate = useNavigate();
  const here = useQuery({
    queryKey: ["evidence-uses", code, row.label], queryFn: () => sourceUses(code, row.label), staleTime: 0,
  });
  const linked = useQuery({
    queryKey: itemInLinkedKey(code, row.label), queryFn: () => linkedCasesApi.itemUse(code, row.label), staleTime: 0,
  });
  const there = linked.data?.find((r) => r.link_id === linkId);
  const flags = [...new Set(row.there.flatMap((t) => t.flags))];
  return (
    <>
      <ItemHead label={<RefLink to={evidenceUrl(code, row.label)}><span className="id">{row.label}</span></RefLink>}
        tag={row.kind ? fileTag(row.file_name, row.kind) : undefined} title={row.title}
        status={flags.length > 0 && flags.map((f) => <StatusChip key={f} tone="info">{f}</StatusChip>)}>
        {row.there.map((t) => (
          <p key={t.label} className="shared-where">
            {whereThere(t, other, (iso) => formatDate(iso))}{t.other_version && ` ${other} has another version.`}
          </p>
        ))}
      </ItemHead>
      {row.differs.length > 0 && (
        <div className="shared-differs" role="note">
          <StatusChip tone="warn">Differs</StatusChip>
          <ul>{row.differs.map((d) => <li key={d}>{d}</li>)}</ul>
        </div>
      )}
      <Uses title="In this case" query={here} count={here.data?.length}>
        {here.data?.map((u) => (
          <UseLine key={u.id} use={u} target={{
            kind: u.claim ? "claim" : "proposition", local_id: u.target, title: (u.claim ? u.claim_title : u.proposition?.text) ?? "",
          }} code={code} quote={passageText(u)}>
            <RefLink to={readerUrl(code, u.label, u.version, u.page_start, { anchor: u.anchor_id })}>
              Version {u.version}{u.locator_label ? ` · ${u.locator_label}` : u.page_start ? ` · page ${u.page_start}` : ""}
            </RefLink>
          </UseLine>
        ))}
      </Uses>
      <Uses title={`In ${other}`} query={linked} count={there?.uses?.length ?? 0}>
        {there?.uses?.map((u) => (
          <UseLine key={u.id} use={u} target={u.target} quote={passageText(u)}>
            <RefLink to={`${readerHref(other, u.label, u.version, u.page, u.anchor_id)}&from=${encodeURIComponent(code)}`}>
              Read there (read-only)
            </RefLink>
          </UseLine>
        ))}
      </Uses>
      {!!there?.events?.length && (
        <PanelSection title={`Chronology in ${other}`} count={there.events.length}>
          <ul className="shared-events">
            {there.events.map((e, i) => <li key={i}>{e.date} · {e.event}</li>)}
          </ul>
        </PanelSection>
      )}
      <div className="shared-acts">
        <Button onClick={() => navigate(evidenceUrl(code, row.label))}>Open {row.label}</Button>
        <Button type="text" onClick={onLinkDetails}>Show link details</Button>
      </div>
    </>
  );
}

function Uses({ title, query, count, children }: {
  title: string;
  query: { isPending: boolean; isError: boolean; refetch: () => unknown };
  count?: number;
  children: ReactNode;
}) {
  return (
    <PanelSection title={title} count={query.isPending || query.isError ? undefined : count}>
      <div className="shared-uses">
        {query.isPending ? <Skeleton active title={false} /> : query.isError ? (
          <div role="alert">Couldn't load these links. <Button size="small" onClick={() => query.refetch()}>Retry</Button></div>
        ) : count ? children : <span className="muted">No links to show</span>}
      </div>
    </PanelSection>
  );
}

function UseLine({ use, target, code, quote, children }: {
  use: { direction: string; direction_label: string };
  target: SharedUses["uses"][number]["target"];
  /** Set for this case's own claims, which open. */
  code?: string;
  quote: string;
  children: ReactNode;
}) {
  const id = <span className="id">{target.local_id}</span>;
  return (
    <article className="shared-use">
      <div>
        <DirectionDot direction={use.direction} /> {useWords(use)}{" "}
        {code ? <RefLink to={targetUrl(code, target)}>{id}</RefLink> : id} {target.title}
      </div>
      {quote && <div className="quote shared-quote">“{quote}”</div>}
      <div>{children}</div>
    </article>
  );
}
