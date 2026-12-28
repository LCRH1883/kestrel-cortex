import type { UseQueryResult } from "@tanstack/react-query";
import { Alert, Skeleton } from "antd";
import type { ReactNode } from "react";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, ListRow } from "@caseorg/ui/shell/parts";
import { arrowNav } from "../authorities/listNav";
import { jurisdictionInfo, type Jurisdiction, type Paged, type SearchHit } from "./api";
import { Pager } from "./lawParts";
import type { SectionRef } from "./legislationMenus";
import { JurisdictionTag } from "./provincialImport";

/** Centre: the sections that hold the words searched for. */
export function SearchHits({ q, sj, search, actions, bindSection, onOpen, onPage }: {
  q: string;
  sj?: Jurisdiction;
  search: UseQueryResult<Paged<SearchHit>, Error>;
  actions: ReactNode;
  bindSection: (ref: SectionRef) => object;
  onOpen: (id: number) => void;
  onPage: (n: number) => void;
}) {
  const data = search.data;
  return (
    <>
      <PageHeader title={`Sections matching “${q}”`} sub={sj ? jurisdictionInfo(sj).name : "All jurisdictions"} actions={actions} />
      <div className="au-scroll">
        {search.isPending ? (
          <div className="au-pad"><Skeleton active /></div>
        ) : search.isError ? (
          <div className="au-pad"><Alert type="error" title="Search failed" description={search.error.message} /></div>
        ) : !data || data.results.length === 0 ? (
          <EmptyState title={`No section matches “${q}”${sj ? ` in ${jurisdictionInfo(sj).name} laws` : ""}`}>
            Only the laws on this computer are searched.
          </EmptyState>
        ) : (
          <>
            <div onKeyDown={arrowNav}>
              {data.results.map((h) => (
                <div key={h.section_id} {...bindSection({ id: h.section_id, label: h.label, title: h.instrument_title })}>
                  <ListRow
                    className="lg-hit"
                    withLinks
                    onClick={() => onOpen(h.section_id)}
                    title={
                      <>
                        <span className="mono lg-hit-label">s. {h.label}</span>
                        {h.missing_from_source && <>Earlier copy · </>}
                        {h.repealed && <>Repealed · </>}
                        {h.heading || <span className="muted">No heading</span>}
                      </>
                    }
                    meta={
                      <span title={`${jurisdictionInfo(h.jurisdiction).name} · ${h.instrument_title}`}>
                        <JurisdictionTag jur={h.jurisdiction ?? "ca"} nameToo={false} /> {h.instrument_title}{" "}
                        <span className="mono">{h.instrument_code}</span>
                      </span>
                    }
                    secondary={
                      <span className="lg-snippet">
                        {h.snippet.map((seg, i) => (seg.hit ? <mark key={i}>{seg.text}</mark> : <span key={i}>{seg.text}</span>))}
                      </span>
                    }
                  />
                </div>
              ))}
            </div>
            {data.pages > 1 && <Pager page={data.page} pages={data.pages} onPage={onPage} />}
          </>
        )}
      </div>
    </>
  );
}
