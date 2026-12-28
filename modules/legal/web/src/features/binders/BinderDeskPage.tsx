import { keepOpenRow } from "@caseorg/core-web/features/keepOpenRow";
import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { BookOutlined, CloseOutlined, DisplayIcon, PlusOutlined, PrinterOutlined } from "@caseorg/ui/icons";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Spin, type InputRef } from "antd";
import { useCallback, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { AddLeavesForm } from "./AddLeavesForm";
import { BinderTree } from "./BinderTree";
import { useBinderMenus } from "./binderMenus";
import { EditionState, leaves, useEditionRefresh } from "./binderParts";
import { CandidateDetails } from "./CandidateDetails";
import { AliasForm, AliasList, ExhibitForm, ExhibitList } from "./CaseLabels";
import { ChatExhibitCopies, useChatExhibitCopies } from "./ChatExhibitCopies";
import { EditionDetails } from "./EditionPanel";
import { LeafDetails, LeafMap } from "./LeafMap";
import { LookupResults } from "./LookupResults";
import { NewBinderForm } from "./NewBinderForm";
import { FieldLookup, LookupBox } from "./PaperLookup";
import { PrintIndex } from "./PrintIndex";
import { RuleChecklist } from "./RuleChecklist";
import type { AliasRow, BinderRow, Candidate, EditionDetail, ExhibitRow, ResolveResult } from "./types";
import "./binders.css";

/*
 * Binder desk: /c/:code/binders
 *   ?q=        current paper lookup (forward or reverse)
 *   ?edition=  edition shown in the leaf map
 *   ?print=    print-friendly private index of that edition (opened in a new tab)
 *   ?export=1  open the Edition tab with that frozen edition's hearing pack export dialog
 *   ?copies=1  open on the list of exhibit copies of chat messages
 */
export function BinderDeskPage() {
  const { code = "" } = useParams();
  const [params] = useSearchParams();
  const print = Number(params.get("print"));
  if (print) {
    return (
      <div className="bl-print">
        <PrintIndex code={code} editionId={print} />
      </div>
    );
  }
  return <BinderDesk key={code} code={code} />;
}

type Selection = { kind: "leaf"; id: number } | { kind: "candidate"; candidate: Candidate } | null;
type RightTab = "selection" | "edition" | "add";

/** Binders, labels and exhibits (left) · paper lookup over the leaf map or its results (centre) · leaf, edition and add forms (right). */
function BinderDesk({ code }: { code: string }) {
  const [params, setParams] = useSearchParams();
  const query = params.get("q") ?? "";
  const editionParam = Number(params.get("edition")) || null;
  const [view, setView] = useState<"lookup" | "map" | "copies">(
    params.get("copies") === "1" ? "copies" : query ? "lookup" : "map",
  );
  const [selection, setSelection] = useState<Selection>(null);
  const [rightTab, setRightTab] = useState<RightTab>(() => (params.get("export") === "1" ? "edition" : "selection"));
  const [reveal, setReveal] = useState(() => (params.get("export") === "1" ? 1 : 0));
  const [fields, setFields] = useState(false);
  const newBinderTitle = useRef<InputRef>(null);

  const binders = useQuery({
    queryKey: ["binders", code],
    queryFn: () => api<BinderRow[]>(`proceedings/${code}/binders`),
  });
  const aliases = useQuery({ queryKey: ["binder-aliases", code], queryFn: () => api<AliasRow[]>(`proceedings/${code}/aliases`) });
  const exhibits = useQuery({ queryKey: ["binder-exhibits", code], queryFn: () => api<ExhibitRow[]>(`proceedings/${code}/exhibits`) });
  const copies = useChatExhibitCopies(code);
  const result = useQuery({
    queryKey: ["binder-resolve", code, query],
    queryFn: () => api<ResolveResult>(`proceedings/${code}/binders/resolve?q=${encodeURIComponent(query)}`),
    enabled: query.trim() !== "",
  });

  const allEditions = (binders.data ?? []).flatMap((b) => b.editions);
  // Without ?edition=, show the newest edition of the first binder that has one (the URL is left as it is).
  const shownEdition =
    editionParam && allEditions.some((e) => e.id === editionParam)
      ? editionParam
      : ((binders.data ?? []).find((b) => b.editions.length > 0)?.editions.at(-1)?.id ?? null);
  const edition = useQuery({
    queryKey: ["binder-edition", code, shownEdition],
    queryFn: () => api<EditionDetail>(`proceedings/${code}/binder-editions/${shownEdition}`),
    enabled: shownEdition != null,
  });
  const refreshEdition = useEditionRefresh(code, shownEdition);
  const shownBinder = binders.data?.find((b) => b.editions.some((e) => e.id === shownEdition));

  function update(next: Record<string, string | null>) {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) {
      if (v) p.set(k, v);
      else p.delete(k);
    }
    setParams(p, { replace: false });
  }

  function open(tab: RightTab) {
    setRightTab(tab);
    setReveal((n) => n + 1);
  }

  function runQuery(q: string) {
    update({ q: q || null });
    setView(q ? "lookup" : "map");
    if (selection?.kind === "candidate") setSelection(null);
  }

  function showEdition(id: number) {
    update({ edition: String(id) });
    setView("map");
    setSelection(null);
  }

  // ---------------------------------------------------------------- context menus
  /** "Export hearing pack…" from an edition's menu: the edition whose export dialog opens once it shows. */
  const [exportFor, setExportFor] = useState<number | null>(null);
  const exportOpened = useCallback(() => setExportFor(null), []);
  const menus = useBinderMenus(code, {
    showEdition,
    editionTab: (id) => {
      if (id !== shownEdition || view !== "map") showEdition(id);
      open("edition");
    },
    addTab: (id) => {
      if (id !== shownEdition || view !== "map") showEdition(id);
      open("add");
    },
    exportPack: (id) => {
      if (id !== shownEdition || view !== "map") showEdition(id);
      setExportFor(id);
      open("edition");
    },
    selectLeaf: (id) => {
      setSelection({ kind: "leaf", id });
      open("selection");
    },
    findElsewhere: runQuery,
    showCandidate: (c) => {
      update({ edition: String(c.edition_id) });
      setView("map");
      setSelection({ kind: "leaf", id: c.leaf_id });
      open("selection");
    },
  });

  const lookupActive = query.trim() !== "" && view === "lookup";
  const ed = edition.data;
  const leaf = selection?.kind === "leaf" && ed ? ed.leaves.find((l) => l.leaf_id === selection.id) : undefined;

  // ---------------------------------------------------------------- left

  const tools = useListTools(binders.data ?? [], {
    Title: b => b.title, Purpose: b => b.purpose, Audience: b => b.audience, Editions: b => b.editions.length,
  }, "binders");
  const selectedEdition = view !== "copies" && (view === "map" || !query) ? shownEdition : null;
  const visibleBinders = keepOpenRow(binders.data ?? [], tools.rows, b => b.editions.some(e => e.id === selectedEdition));
  const newBinder = () => {
    open("add");
    requestAnimationFrame(() => {
      newBinderTitle.current?.input?.scrollIntoView({ block: "center" });
      newBinderTitle.current?.focus();
    });
  };
  const left = (
    <>
      {visibleBinders !== tools.rows && (
        <div className="u4-pad" role="status">
          Open binder shown outside filters.
          <Button size="small" type="link" onClick={tools.clearFilters}>Clear filters</Button>
        </div>
      )}
      {binders.isError && <Alert type="error" title="Could not load binders" description={String(binders.error)} />}
      {binders.isPending ? (
        <div className="u4-pad"><Spin /></div>
      ) : (
        <BinderTree
          rows={visibleBinders}
          selected={selectedEdition}
          onSelect={showEdition}
          binderMenu={menus.binder}
          editionMenu={menus.edition}
          onBuildFirst={menus.buildFirstEdition}
          building={menus.building}
        />
      )}
      <PanelSection title="Case labels" count={aliases.data?.length}>
        <AliasList code={code} rows={aliases.data ?? []} onQuery={runQuery} />
      </PanelSection>
      <PanelSection title="Exhibits" count={exhibits.data?.length}>
        <ExhibitList code={code} rows={exhibits.data ?? []} onQuery={runQuery} />
      </PanelSection>
      <PanelSection title="Exhibit copies of chats" count={copies.data?.count}>
        <ListRow
          selected={view === "copies"}
          aria-pressed={view === "copies"}
          title="List of copies"
          onClick={() => setView(view === "copies" ? "map" : "copies")}
        />
      </PanelSection>
    </>
  );

  // ---------------------------------------------------------------- centre

  const summary = shownBinder?.editions.find((e) => e.id === shownEdition);
  const header = view === "copies" ? (
    <PageHeader title="Exhibit copies of chats" sub={copies.data ? `${copies.data.count} made in ${code}` : undefined}
      actions={<Button onClick={() => setView("map")}>Back to binders</Button>} />
  ) : ed ? (
    <PageHeader
      title={`${ed.binder.title} · Edition ${ed.number}`}
      sub={
        <span className="bl-sub">
          <EditionState frozen={ed.frozen} />
          <span className="u4-ell" title={ed.binder.audience_label}>{ed.binder.record_profile_label} · {leaves(ed.leaf_count)}</span>
          <RecordLinks code={code} source={`binder:${shownEdition}`} />
        </span>
      }
      actions={<>
        <Button icon={<PrinterOutlined />} aria-label={`Print index of edition ${ed.number}`}
          onClick={() => window.open(`/c/${code}/binders?print=${ed.id}`, "_blank", "noopener")}>
          Print index
        </Button>
        {ed.frozen
          ? <Button type="primary" icon={<PlusOutlined />} loading={menus.building === ed.binder.id} onClick={() => menus.buildFirstEdition(ed.binder.id)}>New edition</Button>
          : <Button type="primary" icon={<PlusOutlined />} onClick={() => open("add")}>Add leaves</Button>}
        {summary && shownBinder && (
          <MoreMenu label={`More actions for edition ${ed.number}`} items={[
            // New edition and Print index are buttons here; the rest is the same as a right-click on the edition and its binder.
            ...menus.binder(shownBinder).filter((i) => "key" in i && (i.key === "copy" || (i.key === "new" && !ed.frozen))),
            ...menus.edition(summary, shownBinder).filter((i) => !("key" in i) || (i.key !== "open" && i.key !== "print")),
          ]} />
        )}
      </>}
    />
  ) : (
    <PageHeader title="Binders" actions={<Button type="primary" icon={<PlusOutlined />} onClick={newBinder}>New binder</Button>} />
  );

  const centre = view === "copies" ? (
    <ChatExhibitCopies code={code} />
  ) : (
    <>
      <div className="bl-bar">
        <LookupBox code={code} query={query} onQuery={runQuery} />
        <Button type="text" icon={<DisplayIcon />} aria-expanded={fields} onClick={() => setFields((v) => !v)}>Find by fields</Button>
        <span className="bl-exact">Exact match, no AI</span>
      </div>
      {fields && <FieldLookup code={code} onQuery={runQuery} />}
      {query.trim() !== "" && (
        <div className="bl-lookup-line">
          <span className="u4-ell">{lookupActive ? "Results for" : "Last lookup:"} <span className="mono">{query}</span></span>
          {lookupActive
            ? <Button size="small" disabled={!shownEdition} onClick={() => setView("map")}>Show the leaf map</Button>
            : <Button size="small" onClick={() => setView("lookup")}>Show the results</Button>}
          <Button size="small" type="text" icon={<CloseOutlined />} aria-label="Clear lookup" title="Clear the lookup and show the leaf map" onClick={() => runQuery("")} />
        </div>
      )}
      <div className="u4-scroll">
        {lookupActive ? (
          <LookupResults
            code={code}
            result={result.data}
            pending={result.isPending}
            error={result.error}
            selected={selection?.kind === "candidate" ? selection.candidate.leaf_id : null}
            onSelect={(c) => {
              setSelection({ kind: "candidate", candidate: c });
              open("selection");
            }}
            menuFor={menus.candidate}
          />
        ) : !shownEdition ? (
          binders.isPending ? null : binders.data?.length ? (
            <EmptyState icon={<BookOutlined />} title="No edition yet">Choose Build first edition under a binder on the left.</EmptyState>
          ) : (
            <EmptyState icon={<BookOutlined />} title={`No binders in ${code} yet`}
              actions={<Button onClick={newBinder}>New binder</Button>}>
              A binder keeps the volume, tab and leaf of every printed page.
            </EmptyState>
          )
        ) : edition.isPending ? (
          <div className="u4-empty"><Spin /></div>
        ) : edition.isError ? (
          <Alert type="error" banner title="Could not load the edition" description={String(edition.error)} />
        ) : ed ? (
          <>
            <RuleChecklist key={ed.binder.id} binder={ed.binder} />
            <LeafMap
              code={code}
              edition={ed}
              selected={selection?.kind === "leaf" ? selection.id : null}
              onSelect={(id) => {
                setSelection({ kind: "leaf", id });
                open("selection");
              }}
              menuFor={(r) => menus.leaf(ed, r)}
            />
          </>
        ) : null}
      </div>
    </>
  );

  // ---------------------------------------------------------------- right

  const selectionTab =
    selection?.kind === "candidate" ? (
        <CandidateDetails
          code={code}
          candidate={selection.candidate}
          onShowInMap={(c) => {
            update({ edition: String(c.edition_id) });
            setView("map");
            setSelection({ kind: "leaf", id: c.leaf_id });
          }}
        />
    ) : leaf && ed ? (
      <LeafDetails code={code} edition={ed} leaf={leaf} onFindElsewhere={runQuery} onRemoved={() => setSelection(null)} />
    ) : (
      <p className="muted u4-pad">Choose a leaf in the map, or a lookup result, to see it here.</p>
    );

  const editionTab = ed ? (
    <EditionDetails
      code={code}
      edition={ed}
      binder={shownBinder}
      onEditionCreated={showEdition}
      exportRequested={exportFor === ed.id}
      onExportOpened={exportOpened}
    />
  ) : (
    <p className="muted u4-pad">Choose an edition in the left panel.</p>
  );

  const addTab = (
    <>
      <PanelSection title={ed ? `Leaves of edition ${ed.number}` : "Leaves"}>
        {ed && !ed.frozen ? (
          <AddLeavesForm code={code} editionId={ed.id} onAdded={refreshEdition} />
        ) : (
          <p className="muted u4-p">
            {ed
              ? `Edition ${ed.number} is frozen. Create a new edition (Edition tab) to map leaves.`
              : "Choose a draft edition to map its leaves."}
          </p>
        )}
      </PanelSection>
      <PanelSection title="Case label">
        <AliasForm code={code} />
      </PanelSection>
      <PanelSection title="Court exhibit">
        <ExhibitForm code={code} />
      </PanelSection>
      <PanelSection title="New binder">
        <NewBinderForm ref={newBinderTitle} code={code} onCreated={showEdition} />
      </PanelSection>
    </>
  );

  const selectionLabel = selection?.kind === "candidate" ? "Match" : "Leaf";

  return (
    <Workspace
      id="binders"
      reveal={{ right: reveal || undefined }}
      left={{
        label: "Binders",
        title: <>Binders {visibleBinders.length > 0 && <span className="view-tab-count">{visibleBinders.length}</span>}</>,
        extra: <>
          <Button size="small" type="text" icon={<PlusOutlined />} aria-label="New binder" title="New binder" onClick={newBinder} />
          {tools.controls}
        </>,
        content: left,
      }}
      right={{
        label: "Binder details",
        activeTab: rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
        tabs: [
          { key: "selection", label: selectionLabel, children: selectionTab },
          { key: "edition", label: "Edition", children: editionTab },
          { key: "add", label: "Add", children: addTab },
        ],
      }}
    >
      {header}
      {centre}
    </Workspace>
  );
}
