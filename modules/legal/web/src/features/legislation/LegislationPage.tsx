import { BookOutlined, SyncOutlined, UploadOutlined } from "@caseorg/ui/icons";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Skeleton } from "antd";
import { useCallback, useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import "@caseorg/core-web/features/chronology/chronology.css";
import "../authorities/authorities.css";
import { lastKeys, readLast, writeLast } from "../lastOpened";
import {
  asJurisdiction,
  getContext,
  getInstrument,
  getSection,
  getStatus,
  isRunning,
  listInstruments,
  searchSections,
  type InstrumentProvenance,
  type Jurisdiction,
} from "./api";
import { JurisdictionMenu, LawList } from "./LawList";
import "./legislation.css";
import { useLegislationMenus, type SectionRef } from "./legislationMenus";
import { ProvincialCatalogue } from "./ProvincialCatalogue";
import { SearchHits } from "./SearchHits";
import { contextKey, PinSectionForm, SectionAbout, SectionHead, SectionNotes, SectionUses } from "./SectionPanels";
import { SectionReader } from "./SectionReader";
import { DownloadPage, LicenceCredit, UpdatePanel } from "./StatusPanel";
import { UploadSavedPage } from "./UploadSavedPage";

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

  // The page's own ⋯ entries, on every view of Legislation.
  const pageItems: ContextMenuItem[] = [
    ...(federal && hasData ? [{ key: "update", label: "Update legislation…", icon: <SyncOutlined />, onSelect: showUpload }] : []),
    { key: "upload", label: "Import a saved page…", icon: <UploadOutlined />, onSelect: showUpload },
  ];
  const more = <MoreMenu label="More legislation actions" items={pageItems} />;

  // ------------------------------------------------------------ centre
  let centre;
  if (sectionId || instId) {
    centre = (
      <SectionReader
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
        sectionMenu={menus.section}
        pageItems={pageItems}
      />
    );
  } else if (q) {
    centre = (
      <SearchHits q={q} sj={sj} search={search} actions={more} bindSection={bindSection}
        onOpen={(id) => openSection(id, false, { jur: undefined })} // the left list follows the opened law
        onPage={(n) => update({ page: n > 1 ? n : undefined })} />
    );
  } else if (!federal) {
    centre = <ProvincialCatalogue key={jur} code={code} jur={jur as Exclude<Jurisdiction, "ca">} params={params} update={update} onUpload={showUpload} more={more} />;
  } else {
    centre = (
      <>
        <PageHeader
          title="Legislation"
          sub={!st ? undefined : hasData ? `Federal Acts${st.include_regulations ? " and regulations" : ""}, on this computer` : running ? "Downloading" : "Not downloaded"}
          actions={more}
        />
        <div className="au-scroll">
          {status.isError ? (
            <div className="au-pad"><Alert type="error" title="Could not read the legislation status" description={status.error.message} /></div>
          ) : !st ? (
            <div className="au-pad"><Skeleton active /></div>
          ) : hasData ? (
            <EmptyState icon={<BookOutlined />} title="Open an Act on the left">
              Or search the words of a section. <LicenceCredit status={st} />
            </EmptyState>
          ) : (
            <DownloadPage status={st} />
          )}
        </div>
      </>
    );
  }

  // ------------------------------------------------------------ right
  const details: React.ReactNode = s ? (
    <>
      <SectionHead section={s} />
      <SectionUses code={code} sectionId={s.id} context={context.data} />
      <SectionNotes code={code} sectionId={s.id} context={context.data} focusNew={noteFor === s.id} onFocused={noteFocused} />
      {context.isError && <p className="u5-hint">Could not load notes and pins: {context.error.message}</p>}
      <SectionAbout section={s} />
    </>
  ) : (
    <div className="u5-pad"><Skeleton active /></div>
  );
  const updateTab = {
    key: "update",
    label: federal && hasData ? "Update" : "Import",
    children: (
      <>
        {federal && hasData && <UpdatePanel status={st} />}
        <UploadSavedPage key={jur} code={code} defaultJurisdiction={jur} />
      </>
    ),
  };
  const reading = !!sectionId && !section.isError;

  return (
    <Workspace
      id="legislation"
      reveal={{ right: sectionId || reveal ? `${sectionId ?? ""}-${reveal}` : undefined }}
      left={{
        title: <JurisdictionMenu value={jur} onChange={switchJurisdiction} />,
        label: "Legislation search and list",
        content: (
          <LawList
            code={code}
            jur={jur}
            status={status}
            running={running}
            hasData={hasData}
            q={q}
            sj={sj}
            kind={kind}
            iq={iq}
            update={update}
            instruments={instruments}
            openId={instId}
            bindRow={(r) => rowMenu.bind(() => menus.instrument(r))}
          />
        ),
      }}
      // Nothing open: only the update and import forms, and only once asked for from ⋯.
      right={reading || instId || reveal ? {
        label: reading ? "Section" : "Legislation",
        activeTab: reading ? rightTab : "update",
        onTabChange: (k) => setRightTab(k as RightTab),
        tabs: [
          ...(reading ? [
            { key: "details", label: "Details", children: details },
            {
              key: "pin",
              label: "Pin",
              children: s && (
                <div className="u5-pad">
                  <PinSectionForm key={s.id} code={code} section={s} onDone={() => setRightTab("details")} />
                </div>
              ),
            },
          ] : []),
          updateTab,
        ],
      } : undefined}
    >
      {centre}
      {rowMenu.menu}
    </Workspace>
  );
}
