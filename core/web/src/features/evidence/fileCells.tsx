import { EllipsisOutlined, LinkOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import type { ColumnsType } from "antd/es/table";
import type { ReactNode } from "react";
import type { EvidenceRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { RecordLinks } from "../links/RecordLinks";
import { CodingBadges } from "./EvidenceCoding";
import { IMPORTANCE, type EvidenceFlag } from "./evidenceFlags";
import type { Coding } from "./evidenceList";
import { fileColumns } from "./FilesColumns";
import type { FileColumn } from "./filesTable";
import { FlagBadges } from "./FlagBadges";
import { fileTag, kindLabel } from "./kinds";
import { ProcessingStatus } from "./ProcessingStatus";
import { relatedListUrl } from "./RelatedEvidence";
import { relationships } from "./Relationship";

export interface FileCellContext {
  code: string;
  itemUrl: (label: string) => string;
  detailsUrl: (label: string) => string;
  /** The label whose direct links are listed, and its row. */
  related: string | null;
  source?: EvidenceRow;
  coding?: Coding;
  flags: Map<string, EvidenceFlag>;
}

const processing = (code: string, r: EvidenceRow) => r.version && (
  <ProcessingStatus run={r.version.extraction} code={code} label={r.label} version={r.version.number} compact />
);

/** The one cell of a narrow list (`withMeta`), or the Title cell of the table: title, links, badges. */
export function FileCell({ row: r, withMeta, ...c }: FileCellContext & { row: EvidenceRow; withMeta?: boolean }) {
  const rating = c.flags.get(r.label)?.importance;
  const pages = r.version?.extraction?.page_count;
  const coded = c.coding?.[r.label];
  return (
    <div className="ev-record">
      <div className="ev-title">
        {withMeta && <RefLink className="id" to={c.itemUrl(r.label)}>{r.label}</RefLink>}
        {!withMeta && r.version && <span className="file-tag">{fileTag(r.version.original_name, r.kind)}</span>}
        <span className="ev-name" title={r.title || r.version?.original_name}>{r.title || r.version?.original_name}</span>
        {!r.area && <RecordLinks code={c.code} source={`evidence:${r.label}`} />}
      </div>
      <div className="ev-meta">
        {withMeta && <span>{[r.placeholder ? "Physical item, no file" : kindLabel(r.kind),
          pages ? `${pages} ${pages === 1 ? "page" : "pages"}` : "",
          r.received_from, formatDate(r.received_on)].filter(Boolean).join(" · ")}</span>}
        {!withMeta && r.placeholder && <span>Physical item, no file</span>}
        {c.source && r.label !== c.source.label && (
          <span className="ev-group-relation">{relationships[r.related_types?.[c.source.label] ?? "related"]} {c.source.label}</span>
        )}
        {!!r.related_labels?.length && (
          <RefLink to={c.related === r.label ? c.detailsUrl(r.label) : relatedListUrl(c.code, r.label)}
            title={c.related === r.label ? `View links for ${r.label}` : `Show ${r.label} and its direct links in All evidence`}>
            <LinkOutlined aria-hidden /> {r.related_labels.length} linked
          </RefLink>
        )}
        {rating && <span className="ev-importance-rating">{IMPORTANCE[rating]}</span>}
        <FlagBadges flags={r.flags} />
        {/* The table has its own Status column for the relevance. */}
        <CodingBadges coded={withMeta ? coded : coded && { ...coded, relevance: "unreviewed" }} />
        {withMeta && processing(c.code, r)}
      </div>
    </div>
  );
}

export function fileTableColumns({ hidden, reviewed, openMenu, ...c }: FileCellContext & {
  hidden: FileColumn[];
  reviewed: ColumnsType<EvidenceRow>[number];
  openMenu: (button: HTMLElement, row: EvidenceRow) => void;
}): { narrow: ColumnsType<EvidenceRow>; wide: ColumnsType<EvidenceRow> } {
  const actions = {
    title: "", width: 54,
    render: (_: unknown, r: EvidenceRow): ReactNode => (
      <Button size="small" type="text" aria-label={`Actions for ${r.label}`} aria-haspopup="menu"
        icon={<EllipsisOutlined />} onClick={(e) => { e.stopPropagation(); openMenu(e.currentTarget, r); }} />
    ),
  };
  return {
    narrow: [{ title: "Evidence", render: (_, r) => <FileCell {...c} row={r} withMeta /> }, actions],
    wide: [
      { key: "label", title: "Label", width: 92, render: (_, r) => <RefLink className="id" to={c.itemUrl(r.label)}>{r.label}</RefLink> },
      ...fileColumns({
        code: c.code, hidden, status: (r) => processing(c.code, r), title: (r) => <FileCell {...c} row={r} />,
        relevance: (l) => c.coding?.[l]?.relevance,
      }),
      { ...reviewed, key: "reviewed" },
      actions,
    ],
  };
}
