import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { ArrowLeftOutlined, ExportOutlined, LeftOutlined, PushpinOutlined, RightOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Segmented, Skeleton } from "antd";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import "../authorities/authorities.css";
import { lastKeys, readLast, writeLast } from "../lastOpened";
import { arrowNav } from "../authorities/listNav";
import "@caseorg/core-web/features/chronology/chronology.css";
import {
  asJurisdiction,
  getContext,
  getInstrument,
  getSection,
  getStatus,
  isRunning,
  jurisdictionInfo,
  listInstruments,
  searchSections,
  type InstrumentDetail,
  type InstrumentProvenance,
  type Jurisdiction,
  type LegislationStatus,
  type SectionDetail,
  type TocEntry,
} from "./api";
import "./legislation.css";
import { Catalogue, JurisdictionFilter, JurisdictionSwitch, JurisdictionTag, LicenceFooter, ProvenanceBar, UploadSavedPage } from "./ProvincialPanels";
import { contextKey, PinSectionForm, SectionFacts, SectionNotes, SectionUses } from "./SectionPanels";
import { useLegislationMenus, type SectionRef } from "./legislationMenus";
import { SectionText } from "./SectionText";
import { DownloadPanel, ImportProgress, LicenceCredit, StatusFlag, UpdatePanel } from "./StatusPanel";
import { formatDate } from "@caseorg/ui/time/zoneTime";

type RightTab = "details" | "pin" | "update";

/*
 * Legislation: /c/:code/legislation   (federal Acts and regulations, offline copy of Justice Canada's XML;
 *                                     Ontario, British Columbia and Alberta law by law, step 7)
 *   ?jur=      ca | on | bc | ab: the jurisdiction the left list shows (default: the open law's, else federal)
 *   ?sj=       search only this jurisdiction (absent = all)
 *   ?cq= ?ck= ?cp=  a province's catalogue (centre, when nothing is open): title search, kind, page
 *   ?q=        full-text search of sections (centre shows the hits)   ?page=  results page
 *   ?kind=     act | regulation (filters the instrument list and the search)
 *   ?iq= ?ip=  filter / page of the instrument list (left)
 *   ?inst=     an instrument's table of contents      ?section=  read one section (its instrument's contents beside it)
 * Every step (search, open, prev/next) is a URL change, so Back and Forward walk through them.
 * Instruments and sections are shared; notes and pins are per proceeding.
 */
export function LegislationPage() {
  const { code = "" } = useParams();
  return <Legislation key={code} code={code} />;
}

function Legislation({ code }: { code: string }) {
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const kind = params.get("kind") ?? "";
  const page = Number(params.get("page")) || 1;
  const iq = params.get("iq") ?? "";
  const ip = Number(params.get("ip")) || 1;
  const sectionId = Number(params.get("section")) || undefined;
  const instParam = Number(params.get("inst")) || undefined;
  const jurParam = asJurisdiction(params.get("jur"));
  const sj = asJurisdiction(params.get("sj"));
  const [rightTab, setRightTab] = useState<RightTab>("details");
  const [reveal, setReveal] = useState(0);

  function update(next: Record<string, string | number | undefined>, replace = false) {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) {
      if (v !== undefined && v !== "") p.set(k, String(v));
      else p.delete(k);
    }
    setParams(p, { replace });
  }

  // ------------------------------------------------------------ data
  const status = useQuery({
    queryKey: ["legislation-status"],
    queryFn: getStatus,
    refetchInterval: (query) => (isRunning(query.state.data?.status) ? 2000 : false),
  });
  const st = status.data;
  const hasData = (st?.counts?.sections ?? 0) > 0;
  const running = isRunning(st?.status);

  // When an import finishes, everything read from the old copy is stale.
  const wasRunning = useRef(running);
  useEffect(() => {
    if (wasRunning.current && !running) {
      for (const k of ["legislation-instruments", "legislation-instrument", "legislation-section", "legislation-search", "legislation-context"])
        qc.invalidateQueries({ queryKey: [k] });
    }
    wasRunning.current = running;
  }, [running, qc]);

  const section = useQuery({
    queryKey: ["legislation-section", sectionId],
    queryFn: () => getSection(sectionId!),
    enabled: !!sectionId,
  });
  const s = sectionId ? section.data : undefined;
  const instId = sectionId ? s?.instrument.id : instParam;
  const instrument = useQuery({
    queryKey: ["legislation-instrument", instId],
    queryFn: () => getInstrument(instId!),
    enabled: !!instId,
    staleTime: 5 * 60_000,
  });
  /** What the open law says about itself (jurisdiction, source, licence…): the instrument, else the section's summary. */
  const prov: InstrumentProvenance = { ...s?.instrument, ...(instrument.data?.id === instId ? instrument.data : undefined) };
  const jur: Jurisdiction = jurParam ?? (instId ? prov.jurisdiction : undefined) ?? "ca";
  const federal = jur === "ca";
  const instruments = useQuery({
    queryKey: ["legislation-instruments", iq, kind, ip, jur],
    queryFn: () => listInstruments(iq, kind, ip, jur),
    enabled: !federal || hasData,
  });
  const search = useQuery({
    queryKey: ["legislation-search", code, q, kind, page, sj],
    queryFn: () => searchSections(code, q, kind, undefined, page, sj),
    enabled: !!q,
  });
  const context = useQuery({
    queryKey: contextKey(code, sectionId ?? 0),
    queryFn: () => getContext(code, sectionId!),
    enabled: !!sectionId,
  });

  // Remember the law last opened in each jurisdiction, and reopen it when that jurisdiction's list is entered with
  // nothing open (once per jurisdiction per visit, so going back to the list or catalogue is respected).
  const openedJur = instrument.data?.id === instId ? instrument.data?.jurisdiction ?? "ca" : undefined;
  useEffect(() => {
    if (instId && openedJur) writeLast(lastKeys.legislation(openedJur), String(instId));
  }, [instId, openedJur]);
  const restored = useRef(new Set<Jurisdiction>());
  const [restoredInst, setRestoredInst] = useState<number>();
  const idle = !sectionId && !instParam && !q && !params.get("cq") && !params.get("ck") && !params.get("cp");
  useEffect(() => {
    if (!idle) restored.current.add(jur);
    if (restored.current.has(jur) || (federal && !hasData)) return;
    restored.current.add(jur);
    const last = Number(readLast(lastKeys.legislation(jur))) || undefined;
    if (!last) return;
    setRestoredInst(last);
    update({ inst: last }, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [idle, jur, federal, hasData]);
  // A remembered law that is no longer there (e.g. after a re-import): forget it and show the list as before.
  useEffect(() => {
    if (!restoredInst || instParam !== restoredInst || !instrument.isError) return;
    writeLast(lastKeys.legislation(jur), undefined);
    setRestoredInst(undefined);
    update({ inst: undefined }, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [restoredInst, instParam, instrument.isError]);

  /** A section link that keeps the search and filters, so "Results" and Back still work from it. */
  function sectionHref(id: number) {
    const p = new URLSearchParams(params);
    p.set("section", String(id));
    p.delete("inst");
    return `/c/${code}/legislation?${p}`;
  }

  function openSection(id: number, replace = false, extra: Record<string, string | undefined> = {}) {
    update({ section: id, inst: undefined, ...extra }, replace);
    if (rightTab === "update") setRightTab("details");
    setReveal((n) => n + 1);
  }

  function switchJurisdiction(j: Jurisdiction) {
    update({ jur: j, inst: undefined, section: undefined, q: undefined, page: undefined, iq: undefined, ip: undefined, cq: undefined, ck: undefined, cp: undefined });
  }

  function showUpload() {
    setRightTab("update");
    setReveal((n) => n + 1);
  }

  const jInfo = jurisdictionInfo(jur);

  // ------------------------------------------------------------ context menus
  /** "Add note…" from a menu: the section whose new-note box takes focus once it shows. */
  const [noteFor, setNoteFor] = useState<number>();
  const noteFocused = useCallback(() => setNoteFor(undefined), []);
  function showSectionTab(id: number, t: RightTab) {
    if (id !== sectionId) openSection(id);
    setRightTab(t);
    setReveal((n) => n + 1);
  }
  const rowMenu = useContextMenuAt();
  const menus = useLegislationMenus(code, {
    openInstrument: (id) => update({ inst: id, section: undefined }),
    openSection: (id) => openSection(id),
    pinSection: (id) => showSectionTab(id, "pin"),
    noteSection: (id) => {
      showSectionTab(id, "details");
      setNoteFor(id);
    },
  });
  const bindSection = (ref: SectionRef) => rowMenu.bind(() => menus.section(ref));

  // ------------------------------------------------------------ left
  const left = (
    <>
      <JurisdictionSwitch value={jur} onChange={switchJurisdiction} />
      <PanelSection title="Search sections">
        <div style={{ margin: "0 -12px" }}>
          <div className="au-search">
            <Input.Search
              key={q}
              allowClear
              size="small"
              aria-label="Search legislation"
              placeholder="Words in a section"
              defaultValue={q}
              onSearch={(v) => update({ q: v.trim() || undefined, page: undefined, section: undefined, inst: undefined })}
            />
            <JurisdictionFilter value={sj} onChange={(v) => update({ sj: v, page: undefined }, !q)} />
            <Segmented
              size="small"
              style={{ marginTop: 6 }}
              aria-label="Kind of instrument"
              value={kind || "all"}
              onChange={(v) => update({ kind: v === "all" ? undefined : String(v), page: undefined, ip: undefined }, true)}
              options={[
                { value: "all", label: "All" },
                { value: "act", label: "Acts" },
                {
                  value: "regulation",
                  label: "Regulations",
                  disabled: sj === "ca" && !st?.include_regulations,
                },
              ]}
            />
          </div>
          {running && st && (
            <div style={{ padding: "0 12px 8px" }}>
              <ImportProgress status={st} />
            </div>
          )}
        </div>
      </PanelSection>
      {federal && !st ? (
        // Federal counts come from the status; don't flash the Download panel while it loads.
        <PanelSection title="Federal legislation">
          <p className="u5-hint">{status.isError ? `Could not read the legislation status: ${status.error.message}` : "Loading…"}</p>
        </PanelSection>
      ) : federal && !hasData ? (
        <DownloadPanel status={st} />
      ) : (
        <PanelSection
          title={`${federal ? "" : "Imported "}${jInfo.name} ${kind === "regulation" ? "regulations" : kind === "act" ? "Acts" : "Acts and regulations"}`}
        >
          <div style={{ margin: "0 -12px" }}>
            {!federal && (
              <RefLink to={`/c/${code}/legislation?jur=${jur}`} className="lg-browse">
                Browse and import {jInfo.name} laws
              </RefLink>
            )}
            <div className="au-search">
              <Input.Search
                key={iq}
                allowClear
                size="small"
                aria-label="Filter instruments by title"
                placeholder={federal ? "Title or chapter" : "Title or citation"}
                defaultValue={iq}
                onSearch={(v) => update({ iq: v.trim() || undefined, ip: undefined }, true)}
              />
            </div>
            {instruments.isError && <p className="u5-hint">Could not load the list: {instruments.error.message}</p>}
            {instruments.isPending && <p className="u5-hint">Loading…</p>}
            {instruments.data?.results.length === 0 && (
              <p className="u5-hint">{iq ? `No title matches “${iq}”.` : federal ? "None." : `No ${jInfo.name} law imported yet.`}</p>
            )}
            <div onKeyDown={arrowNav}>
              {instruments.data?.results.map((r) => (
                <ListRow
                  key={r.id}
                  selected={r.id === instId}
                  onClick={() => update({ inst: r.id, section: undefined })}
                  {...rowMenu.bind(() => menus.instrument(r))}
                  title={<span title={r.short_title || r.code}>{r.short_title || r.code}</span>}
                  trailing={<span className="num muted" title={`${r.section_count} sections`}>{r.section_count}</span>}
                  secondary={
                    <>
                      {/* The list is already one jurisdiction (switch above), so only a different one is tagged. */}
                      {r.jurisdiction && r.jurisdiction !== jur && (
                        <>
                          <JurisdictionTag jur={r.jurisdiction} /> ·{" "}
                        </>
                      )}
                      <span className="mono">{r.citation || r.code}</span>
                      {r.kind === "regulation" && " · regulation"}
                      {r.structured === false && " · split automatically"}
                    </>
                  }
                />
              ))}
            </div>
            {instruments.data && instruments.data.pages > 1 && (
              <Pager page={instruments.data.page} pages={instruments.data.pages} onPage={(n) => update({ ip: n > 1 ? n : undefined }, true)} />
            )}
          </div>
        </PanelSection>
      )}
    </>
  );

  // ------------------------------------------------------------ centre
  let centre;
  if (!sectionId && !instId && !q && !federal) {
    centre = <Catalogue key={jur} code={code} jur={jur as Exclude<Jurisdiction, "ca">} params={params} update={update} onUpload={showUpload} />;
  } else if (!hasData && !sectionId && !instId && !q) {
    centre = (
      <>
        <Toolbar>
          <h1 className="au-title">Legislation</h1>
          <span className="u5-tb-fill" />
          {st && <StatusFlag status={st.status} />}
        </Toolbar>
        <div className="au-scroll">
          {status.isError ? (
            <div style={{ padding: 16 }}>
              <Alert type="error" title="Could not read the legislation status" description={status.error.message} />
            </div>
          ) : (
            <p className="u5-hint" style={{ padding: 16 }}>
              {running
                ? "Downloading federal legislation. You can keep working elsewhere; this screen updates itself."
                : "No legislation downloaded yet. Use “Download legislation” on the left."}
            </p>
          )}
        </div>
      </>
    );
  } else if (sectionId || instId) {
    centre = (
      <Reader
        code={code}
        prov={prov}
        instId={instId}
        hrefFor={sectionHref}
        q={q}
        status={st}
        section={s}
        sectionState={sectionId ? section : undefined}
        instrument={instrument.data}
        instrumentPending={!!instId && instrument.isPending}
        onOpen={openSection}
        onBack={() => update({ section: undefined, inst: undefined })}
        onPin={() => {
          setRightTab("pin");
          setReveal((n) => n + 1);
        }}
        bindSection={bindSection}
      />
    );
  } else if (q) {
    centre = (
      <>
        <Toolbar>
          <h1 className="au-title">Sections matching “{q}”</h1>
          <span className="muted">{sj ? <JurisdictionTag jur={sj} /> : "all jurisdictions"}</span>
          <span className="u5-tb-fill" />
          {search.data && (
            <span className="num muted">
              page {search.data.page} of {Math.max(1, search.data.pages)}
            </span>
          )}
        </Toolbar>
        <div className="au-scroll">
          {search.isPending ? (
            <div style={{ padding: 16 }}>
              <Skeleton active />
            </div>
          ) : search.isError ? (
            <div style={{ padding: 16 }}>
              <Alert type="error" title="Search failed" description={search.error.message} />
            </div>
          ) : search.data.results.length === 0 ? (
            <p className="u5-hint" style={{ padding: 16 }}>
              No section matches “{q}”{sj ? ` in ${jurisdictionInfo(sj).name} laws` : ""}. Only imported laws are searched.
            </p>
          ) : (
            <>
              <div onKeyDown={arrowNav}>
                {search.data.results.map((h) => (
                  <div key={h.section_id} {...bindSection({ id: h.section_id, label: h.label, title: h.instrument_title })}>
                    <ListRow
                      className="lg-hit"
                      withLinks
                      onClick={() => openSection(h.section_id, false, { jur: undefined })} // the left list follows the opened law
                      title={
                        <>
                          <span className="mono lg-hit-label">s. {h.label}</span>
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
              {search.data.pages > 1 && (
                <Pager page={search.data.page} pages={search.data.pages} onPage={(n) => update({ page: n > 1 ? n : undefined })} />
              )}
            </>
          )}
        </div>
      </>
    );
  } else {
    centre = (
      <>
        <Toolbar>
          <h1 className="au-title">Legislation</h1>
          <span className="muted u5-tb-fill">Federal Acts{st?.include_regulations ? " and regulations" : ""}, offline.</span>
          <StatusFlag status={st?.status ?? null} />
        </Toolbar>
        <div className="au-scroll">
          <p className="u5-hint" style={{ padding: 16 }}>
            Search the words of a section on the left, or open an Act from the list to read it.
          </p>
          <p className="lg-small" style={{ padding: "0 16px" }}>
            <LicenceCredit status={st} />
          </p>
        </div>
      </>
    );
  }

  // ------------------------------------------------------------ right
  const needSection = (what: string) => <p className="u5-hint">Open a section to {what}.</p>;
  const details: React.ReactNode = s ? (
    <>
      <SectionFacts section={s} />
      <SectionUses code={code} sectionId={s.id} context={context.data} />
      <SectionNotes code={code} sectionId={s.id} context={context.data} focusNew={noteFor === s.id} onFocused={noteFocused} />
      {context.isError && <p className="u5-hint">Could not load notes and pins: {context.error.message}</p>}
    </>
  ) : sectionId && section.isPending ? (
    <div className="u5-pad">
      <Skeleton active />
    </div>
  ) : (
    needSection("see its notes and pins")
  );

  return (
    <Workspace
      id="legislation"
      reveal={{ right: sectionId || reveal ? `${sectionId ?? ""}-${reveal}` : undefined }}
      left={{ title: "Legislation", label: "Legislation search and list", content: left }}
      right={{
        label: "Section",
        activeTab: rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
        tabs: [
          { key: "details", label: "Details", children: details },
          {
            key: "pin",
            label: "Pin",
            children: s ? (
              <div className="u5-pad">
                <PinSectionForm key={s.id} code={code} section={s} onDone={() => setRightTab("details")} />
              </div>
            ) : (
              needSection("pin it to an argument or allegation")
            ),
          },
          {
            key: "update",
            label: federal ? "Update" : "Import",
            children: (
              <>
                {federal && <UpdatePanel status={st} />}
                <UploadSavedPage key={jur} code={code} defaultJurisdiction={jur} />
              </>
            ),
          },
        ],
      }}
    >
      {centre}
      {rowMenu.menu}
    </Workspace>
  );
}

function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (n: number) => void }) {
  return (
    <div className="lg-pager">
      <Button size="small" type="text" icon={<LeftOutlined />} disabled={page <= 1} onClick={() => onPage(page - 1)}>
        Previous
      </Button>
      <span className="num muted">
        {page} / {pages}
      </span>
      <Button size="small" type="text" disabled={page >= pages} onClick={() => onPage(page + 1)}>
        Next <RightOutlined />
      </Button>
    </div>
  );
}

/** Centre: the instrument's table of contents beside the open section's text. */
function Reader({
  code,
  prov,
  instId,
  q,
  status,
  section,
  sectionState,
  instrument,
  instrumentPending,
  onOpen,
  onBack,
  onPin,
  hrefFor,
  bindSection,
}: {
  code: string;
  prov: InstrumentProvenance;
  instId?: number;
  hrefFor: (id: number) => string;
  q: string;
  status?: LegislationStatus;
  section?: SectionDetail;
  sectionState?: { isPending: boolean; isError: boolean; error: Error | null };
  instrument?: InstrumentDetail;
  instrumentPending: boolean;
  onOpen: (id: number, replace?: boolean) => void;
  onBack: () => void;
  onPin: () => void;
  bindSection: (ref: SectionRef) => ReturnType<ReturnType<typeof useContextMenuAt>["bind"]>;
}) {
  const title = section?.instrument.short_title ?? instrument?.short_title ?? "Legislation";
  const citation = section?.instrument.citation ?? instrument?.citation ?? "";
  const officialUrl = section?.instrument.official_url ?? instrument?.official_url;
  const textRef = useRef<HTMLDivElement>(null);

  // A new section starts at its top.
  useLayoutEffect(() => {
    textRef.current?.scrollTo({ top: 0 });
  }, [section?.id]);

  return (
    <>
      <Toolbar>
        {q && (
          <Button size="small" type="text" icon={<ArrowLeftOutlined />} onClick={onBack} title={`Back to the results for “${q}”`}>
            Results
          </Button>
        )}
        <h1 className="au-title" title={title}>
          {title}
        </h1>
        <span className="mono muted u5-tb-fill" title={citation || undefined}>
          {citation}
        </span>
        {section && (
          <>
            <Button
              size="small"
              icon={<LeftOutlined />}
              disabled={!section.prev_id}
              onClick={() => section.prev_id && onOpen(section.prev_id)}
              aria-label="Previous section"
            >
              Previous
            </Button>
            <Button size="small" disabled={!section.next_id} onClick={() => section.next_id && onOpen(section.next_id)} aria-label="Next section">
              Next <RightOutlined />
            </Button>
            <Button size="small" icon={<PushpinOutlined />} onClick={onPin}>
              Pin
            </Button>
          </>
        )}
        {officialUrl && (
          <Button size="small" type="text" icon={<ExportOutlined />} href={officialUrl} target="_blank" rel="noopener noreferrer" title={officialUrl}>
            Official version
          </Button>
        )}
      </Toolbar>
      <ProvenanceBar code={code} id={instId} p={prov} />
      <div className="lg-reader">
        <nav className="lg-toc" aria-label="Table of contents">
          {instrumentPending ? (
            <div style={{ padding: 12 }}>
              <Skeleton active paragraph={{ rows: 8 }} />
            </div>
          ) : instrument ? (
            <Toc
              toc={instrument.toc}
              current={section?.id}
              hrefFor={hrefFor}
              bindRow={(t) => bindSection({ id: t.id, label: t.label, title, citation })}
            />
          ) : null}
        </nav>
        <div className="lg-body" ref={textRef}>
          {sectionState?.isPending ? (
            <div style={{ padding: 16 }}>
              <Skeleton active />
            </div>
          ) : sectionState?.isError ? (
            <div style={{ padding: 16 }}>
              <Alert type="error" title="Could not load this section" description={sectionState.error?.message} />
            </div>
          ) : section ? (
            <article className="lg-section" aria-labelledby="lg-section-head">
              {section.path && <div className="lg-path">{section.path}</div>}
              {section.heading && <div className="lg-heading">{section.heading}</div>}
              <h2 id="lg-section-head" className="lg-label">
                <RecordLinks code={code} source={`section:${section.id}`} />
                <span className="mono">{section.label}</span>
                {section.repealed && (
                  <span className="u5-flag lg-repealed">
                    <span className="dot m-ring" aria-hidden />
                    Repealed
                  </span>
                )}
              </h2>
              <SectionText text={section.text} />
              <div className="lg-stepper">
                <Button size="small" type="text" icon={<LeftOutlined />} disabled={!section.prev_id} onClick={() => section.prev_id && onOpen(section.prev_id)}>
                  Previous section
                </Button>
                <Button size="small" type="text" disabled={!section.next_id} onClick={() => section.next_id && onOpen(section.next_id)}>
                  Next section <RightOutlined />
                </Button>
              </div>
            </article>
          ) : instrument ? (
            <div className="lg-section">
              <div className="lg-heading">{instrument.long_title || instrument.short_title}</div>
              <p className="muted">
                {instrument.toc.length.toLocaleString()} sections
                {instrument.in_force_start ? ` · consolidated to ${instrument.in_force_start}` : ""}
                {!instrument.in_force_start && instrument.currency_date ? ` · current to ${instrument.currency_date.slice(0, 10)}` : ""}
                {instrument.last_amended ? ` · last amended ${instrument.last_amended}` : ""}
              </p>
              <p className="u5-hint" style={{ padding: 0 }}>
                Choose a section in the contents.
              </p>
            </div>
          ) : null}
          <footer className="lg-footer">
            <LicenceFooter p={prov} officialUrl={officialUrl}>
              <LicenceCredit status={status} />
              {status?.commit_sha && (
                <>
                  {" "}
                  Version <span className="mono">{status.commit_sha.slice(0, 10)}</span>
                  {status.imported_at && <>, imported {formatDate(status.imported_at)}</>}.
                </>
              )}
            </LicenceFooter>
          </footer>
        </div>
      </div>
    </>
  );
}

/** Table of contents: part/division headings as they change, then each section as a link. */
function Toc({
  toc,
  current,
  hrefFor,
  bindRow,
}: {
  toc: TocEntry[];
  current?: number;
  hrefFor: (id: number) => string;
  /** Context-menu handlers for one section of the contents. */
  bindRow: (t: TocEntry) => object;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.querySelector<HTMLElement>('[aria-current="true"]')?.scrollIntoView({ block: "center" });
  }, [current, toc]);
  // Headings are "PART 1 — … › Access › Right of Access". Only the levels that change are shown, each once,
  // indented by depth, instead of repeating the whole path above every group.
  let last: string[] = [];
  return (
    <div ref={ref}>
      {toc.map((t) => {
        const segs = t.path ? t.path.split(" › ") : last;
        let same = 0;
        while (same < segs.length && same < last.length && segs[same] === last[same]) same++;
        const heads = t.path ? segs.slice(same).map((text, i) => ({ text, depth: same + i })) : [];
        if (t.path) last = segs;
        return (
          <div key={t.id}>
            {heads.map((h) => (
              <div
                key={h.depth}
                className={`lg-toc-path${h.depth > 0 ? " lg-toc-path--sub" : ""}`}
                style={{ paddingLeft: 12 + Math.min(h.depth, 3) * 10 }}
              >
                {h.text}
              </div>
            ))}
            <div {...bindRow(t)}>
              <RefLink
                to={hrefFor(t.id)}
                className={`lg-toc-row${t.id === current ? " lg-toc-current" : ""}${t.repealed ? " lg-toc-repealed" : ""}`}
                title={t.heading ? `s. ${t.label} ${t.heading}` : `s. ${t.label}`}
              >
                <span className="lg-toc-inner" aria-current={t.id === current ? "true" : undefined}>
                  <span className="mono lg-toc-label">{t.label}</span>
                  <span className="lg-toc-heading">{t.heading || (t.repealed ? "Repealed" : "")}</span>
                </span>
              </RefLink>
            </div>
          </div>
        );
      })}
    </div>
  );
}
