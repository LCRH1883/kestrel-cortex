import type { UseQueryResult } from "@tanstack/react-query";
import { Button, Input } from "antd";
import { useState } from "react";
import { FilterOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { arrowNav } from "../authorities/listNav";
import { asJurisdiction, JURISDICTIONS, jurisdictionInfo, type InstrumentRow, type Jurisdiction, type LegislationStatus, type Paged } from "./api";
import { KINDS, Pager, sectionCount } from "./lawParts";
import { JurisdictionTag } from "./provincialImport";
import { ImportProgress, StatusFlag } from "./StatusPanel";

const JURISDICTION_NAMES = JURISDICTIONS.map((j) => ({ value: j.value, label: j.value === "ca" ? "Canada (federal)" : j.name }));

/** Heading of the left pane: which jurisdiction the list shows (URL ?jur=). */
export function JurisdictionMenu({ value, onChange }: { value: Jurisdiction; onChange: (j: Jurisdiction) => void }) {
  return <PickMenu label="Jurisdiction" hideLabel value={value} onChange={onChange} options={JURISDICTION_NAMES} />;
}

/** Left: search the words of a section, and the laws of one jurisdiction that are on this computer. */
export function LawList({ code, jur, status, running, hasData, q, sj, kind, iq, update, instruments, openId, bindRow }: {
  code: string;
  jur: Jurisdiction;
  status: UseQueryResult<LegislationStatus, Error>;
  running: boolean;
  hasData: boolean;
  q: string;
  /** Search only this jurisdiction. */
  sj?: Jurisdiction;
  kind: string;
  /** Title filter of the list. */
  iq: string;
  update: (next: Record<string, string | number | undefined>, replace?: boolean) => void;
  instruments: UseQueryResult<Paged<InstrumentRow>, Error>;
  openId?: number;
  bindRow: (r: InstrumentRow) => object;
}) {
  const [filtering, setFiltering] = useState(!!iq);
  const federal = jur === "ca";
  const st = status.data;
  const empty = federal && !hasData;
  const name = jurisdictionInfo(jur).name;
  const what = kind === "regulation" ? "regulations" : kind === "act" ? "Acts" : federal && !st?.include_regulations ? "Acts" : "laws";
  const showFilter = filtering || !!iq;
  const rows = instruments.data;
  return (
    <div className="lg-list">
      {(!empty || !!q) && (
        <>
          <div className="au-search">
            <Input.Search
              key={q}
              allowClear
              aria-label="Search legislation"
              placeholder="Words in a section"
              defaultValue={q}
              onSearch={(v) => update({ q: v.trim() || undefined, page: undefined, section: undefined, inst: undefined })}
            />
          </div>
          <div className="lg-filters">
            <PickMenu
              outlined
              label="Search in"
              value={sj ?? "all"}
              onChange={(v) => update({ sj: asJurisdiction(v), page: undefined }, !q)}
              options={[{ value: "all", label: "All jurisdictions" }, ...JURISDICTION_NAMES]}
            />
            <PickMenu
              outlined
              label="Type"
              value={kind || "all"}
              onChange={(v) => update({ kind: v === "all" ? undefined : v, page: undefined, ip: undefined }, true)}
              options={KINDS.map((k) =>
                k.value === "regulation" && sj === "ca" && !st?.include_regulations
                  ? { ...k, disabled: true, reason: "Federal regulations are not downloaded. Choose Update legislation under ⋯." }
                  : k,
              )}
            />
          </div>
        </>
      )}
      {(running || (federal && st?.incomplete)) && st && !empty && <div className="lg-pane-pad"><ImportProgress status={st} /></div>}
      {federal && !st ? (
        <p className="u5-hint">{status.isError ? `Could not read the legislation status: ${status.error.message}` : "Loading…"}</p>
      ) : empty ? (
        <>
          <ListRow selected title="Federal law" secondary={<StatusFlag status={st!.status} incomplete={st?.incomplete} />} />
          <p className="lg-pane-pad lg-small">
            Laws of Ontario, British Columbia and Alberta are added one at a time. Choose the province above.
          </p>
        </>
      ) : (
        <PanelSection
          title={`${name} ${what}`}
          extra={
            <Button size="small" type="text" icon={<FilterOutlined />} aria-label="Filter the list by title" title="Filter the list by title"
              aria-expanded={showFilter} onClick={() => { if (iq) update({ iq: undefined, ip: undefined }, true); setFiltering(!showFilter); }} />
          }
        >
          <div className="au-flush">
            {!federal && (
              <RefLink to={`/c/${code}/legislation?jur=${jur}`} className="lg-browse">Browse and import {name} laws</RefLink>
            )}
            {showFilter && (
              <div className="au-search">
                <Input.Search
                  key={iq}
                  allowClear
                  aria-label="Filter instruments by title"
                  placeholder={federal ? "Title or chapter" : "Title or citation"}
                  defaultValue={iq}
                  onSearch={(v) => update({ iq: v.trim() || undefined, ip: undefined }, true)}
                />
              </div>
            )}
            {instruments.isError && <p className="u5-hint">Could not load the list: {instruments.error.message}</p>}
            {instruments.isPending && <p className="u5-hint">Loading…</p>}
            {rows?.results.length === 0 && (
              <p className="u5-hint">{iq ? `No title matches “${iq}”.` : federal ? "None." : `No ${name} law imported yet.`}</p>
            )}
            <div onKeyDown={arrowNav}>
              {rows?.results.map((r) => (
                <ListRow
                  key={r.id}
                  selected={r.id === openId}
                  onClick={() => update({ inst: r.id, section: undefined })}
                  {...bindRow(r)}
                  title={<span title={r.short_title || r.code}>{r.short_title || r.code}</span>}
                  trailing={<span className="num muted" title={sectionCount(r.section_count)}>{r.section_count}</span>}
                  secondary={
                    <>
                      {/* The list is already one jurisdiction, so only a different one is tagged. */}
                      {r.jurisdiction && r.jurisdiction !== jur && <><JurisdictionTag jur={r.jurisdiction} /> · </>}
                      <span className="mono">{r.citation || r.code}</span>
                      {r.kind === "regulation" && " · regulation"}
                      {r.structured === false && " · split automatically"}
                    </>
                  }
                />
              ))}
            </div>
            {rows && rows.pages > 1 && <Pager page={rows.page} pages={rows.pages} onPage={(n) => update({ ip: n > 1 ? n : undefined }, true)} />}
          </div>
        </PanelSection>
      )}
    </div>
  );
}
