import { CheckOutlined, EditOutlined, ExportOutlined, LockOutlined, PlusOutlined, StopOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Spin } from "antd";
import { useEffect, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, ListRow, StatusChip } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { productionApi, productionKeys, type ExportKind } from "./api";
import { RecordSentModal } from "./DeliveryDialog";
import { EntryGrid } from "./EntryGrid";
import { PrivilegeListView } from "./PrivilegeListView";
import { EditionSummary, EntryPanel, ProblemList } from "./ProblemsPanel";
import { AddDocumentsModal, ExportModal, FreezeModal, NewProductionModal, type DraftChoice } from "./ProductionDialogs";
import { ProductionTabs, useProductionView } from "./ProductionTabs";
import { ReasonButton } from "./ReasonButton";
import { editionMeta, moreMenu, productionAddSelection, sentWords, toolbarControls } from "./words";
import "../register/courtLists.css";
import "./production.css";

/*
 * Court case → Productions: /c/:code/productions
 *   ?edition=  the edition shown (default: the newest edition of the first production)
 *   ?entry=    the document whose problems the right panel shows
 *   ?add=EV-…  open "Add documents" with these labels chosen (from the evidence list's "Add to production…")
 *   ?view=privilege  the privilege list (Form 22 Part 4) instead: ?version= and ?row= choose what it shows
 */
export function ProductionsPage() {
  const { code = "" } = useParams();
  const view = useProductionView();
  return view === "privilege" ? <PrivilegeListView key={code} code={code} /> : <Productions key={code} code={code} />;
}

type Dialog = null | "new" | "add" | "freeze" | "sent" | { export: ExportKind };

function Productions({ code }: { code: string }) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [params, setParams] = useSearchParams();
  const addParam = params.get("add");
  const [dialog, setDialog] = useState<Dialog>(addParam ? "add" : null);
  const [addInitial, setAddInitial] = useState(() => productionAddSelection(params));
  function closeAdd() {
    setAddInitial({ labels: [], version: undefined });
    setDialog(null);
  }
  const [reveal, setReveal] = useState(0);
  const [panel, setPanel] = useState("document");

  const list = useQuery({ queryKey: productionKeys.list(code), queryFn: () => productionApi.list(code) });
  const productions = list.data ?? [];
  const allEditions = productions.flatMap((p) => p.editions);
  const editionParam = Number(params.get("edition")) || null;
  const editionId = editionParam && allEditions.some((e) => e.id === editionParam)
    ? editionParam : (productions[0]?.editions.at(-1)?.id ?? null);
  const production = productions.find((p) => p.editions.some((e) => e.id === editionId));
  const entryId = Number(params.get("entry")) || null;

  const edition = useQuery({
    queryKey: productionKeys.edition(code, editionId),
    queryFn: () => productionApi.edition(code, editionId!),
    enabled: editionId != null,
  });
  const ed = edition.data?.id === editionId ? edition.data : undefined;
  // A draft is checked when it opens and again on Check; a frozen edition was checked at freeze.
  const preflight = useQuery({
    queryKey: productionKeys.preflight(code, editionId),
    queryFn: () => productionApi.preflight(code, editionId!),
    enabled: !!ed && !ed.frozen && ed.entries.length > 0,
  });
  const check = preflight.data && ed && !ed.frozen ? preflight.data : undefined;

  // "Add to production…" from the evidence list: drop ?add= from the URL once the dialog has it.
  useEffect(() => {
    if (!addParam) return;
    const next = new URLSearchParams(params);
    next.delete("add");
    next.delete("add-version");
    setParams(next, { replace: true });
  }, [addParam, params, setParams]);

  function show(next: { edition?: number | null; entry?: number | null }) {
    const p = new URLSearchParams(params);
    if (next.edition !== undefined) {
      if (next.edition) p.set("edition", String(next.edition));
      else p.delete("edition");
      p.delete("entry");
    }
    if (next.entry !== undefined) {
      if (next.entry) p.set("entry", String(next.entry));
      else p.delete("entry");
    }
    setParams(p);
  }

  const openEntry = (id: number) => {
    show({ entry: id });
    setPanel("document");
    setReveal((n) => n + 1);
  };

  const newEdition = useMutation({
    mutationFn: () => {
      const last = production!.editions.filter((e) => e.frozen).at(-1);
      return productionApi.newEdition(code, production!.id, last?.id ?? null);
    },
    onSuccess: (created) => {
      void qc.invalidateQueries({ queryKey: productionKeys.list(code) });
      message.success(`Edition ${created.number} started as a draft, with the documents of the edition before. Their numbers stay.`);
      show({ edition: created.id });
    },
    onError: (err: Error) => message.error(err.message),
  });

  const controls = toolbarControls(ed, check);
  const more = moreMenu(production, ed).map((m) => ({
    key: m.key, label: m.label, disabled: m.disabled, reason: m.reason,
    onSelect: () => {
      if (m.key === "new_edition") newEdition.mutate();
      if (m.key === "private_log") setDialog({ export: "private-log" });
      if (m.key === "record_sent") setDialog("sent");
    },
  }));
  const drafts: DraftChoice[] = productions.flatMap((p) => p.editions.filter((e) => !e.frozen)
    .map((e) => ({ editionId: e.id, label: `${p.title}, edition ${e.number} (draft)` })));
  const existing = (id: number) => (id === ed?.id ? ed.entries.map((e) => e.label) : []);

  const left = (
    <div {...(productions.length ? { role: "list", "aria-label": "Productions and editions" } : {})}>
      {list.isPending && <Spin />}
      {list.isError && <Alert type="error" title={list.error.message} />}
      {list.isSuccess && productions.length === 0 && <p className="court-note">No productions yet.</p>}
      {productions.map((p) => (
        <div role="listitem" key={p.id} className="prd-prod">
          <div className="prd-prod-title">{p.title}{p.recipient && <span>For {p.recipient}</span>}</div>
          {p.editions.map((e) => (
            <ListRow key={e.id} selected={e.id === editionId}
              title={<>{e.frozen ? <LockOutlined aria-hidden /> : <EditOutlined aria-hidden />} Edition {e.number}</>} secondary={editionMeta(e)} onClick={() => show({ edition: e.id })} />
          ))}
        </div>
      ))}
    </div>
  );

  const newProduction = (
    <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setDialog("new")}>New production…</Button>
  );
  const checkNow = () => void preflight.refetch().then(() => message.info("Checked."));
  const overflow = [
    ...(ed?.frozen ? [
      { key: "add", label: "Add documents", icon: <PlusOutlined />, ...controls.add, onSelect: () => setDialog("add") },
      { key: "freeze", label: "Freeze", icon: <LockOutlined />, ...controls.freeze, onSelect: () => setDialog("freeze") },
    ] : []),
    { key: "check", label: "Check", icon: <CheckOutlined />, ...controls.check, onSelect: checkNow },
    ...(ed?.frozen ? [] : [
      { key: "export", label: "Export", icon: <ExportOutlined />, ...controls.export, onSelect: () => setDialog({ export: "folder" }) },
    ]),
    { type: "divider" as const, key: "d-more" },
    ...more,
  ];
  const problems = check?.blockers.length ?? 0;

  return (
    <Workspace
      id="productions"
      left={{
        title: "Productions",
        extra: <Button size="small" type="text" icon={<PlusOutlined aria-hidden />} onClick={() => setDialog("new")}>New</Button>,
        content: left,
      }}
      right={ed ? {
        label: "Problems and details",
        activeTab: entryId ? panel : panel === "document" ? (ed.frozen ? "edition" : "problems") : panel,
        onTabChange: setPanel,
        tabs: [
          { key: "problems", label: "Problems", children: <ProblemList code={code} edition={ed} preflight={check} onOpen={openEntry} /> },
          {
            key: "document", label: "Document",
            children: <EntryPanel code={code} edition={ed} preflight={check} entryId={entryId} onRemoved={() => show({ entry: null })} />,
          },
          { key: "edition", label: "Edition", children: <EditionSummary edition={ed} preflight={check} /> },
        ],
      } : { title: "Problems", label: "Problems and details", content: <p className="court-note">Choose a production.</p> }}
      reveal={{ right: entryId ? `${entryId}-${reveal}` : undefined }}
      limits={{ left: { def: 224, min: 190, max: 360 }, right: { def: 328, min: 290, max: 640 } }}
    >
      <PageHeader title="Productions" sub="Numbered sets of documents you give to the other side" actions={!ed ? newProduction : <>
        {ed.frozen
          ? <ReasonButton primary label="Export" icon={<ExportOutlined aria-hidden />} control={controls.export} onClick={() => setDialog({ export: "folder" })} />
          : <>
            <ReasonButton label="Add documents" icon={<PlusOutlined aria-hidden />} control={controls.add} onClick={() => setDialog("add")} />
            <ReasonButton primary label="Freeze" icon={<LockOutlined aria-hidden />} control={controls.freeze} onClick={() => setDialog("freeze")} />
          </>}
        <MoreMenu label="More production actions" items={overflow} />
      </>} />
      <ProductionTabs code={code} />
      <div className="court-page prd-centre">
        {ed && production && (
          <div className="prd-head">
            <h2 className="prd-h">{production.title}</h2>
            <StatusChip tone={ed.frozen ? "ok" : "neutral"}>Edition {ed.number}, {ed.frozen ? "frozen" : "draft"}</StatusChip>
            <p role="status">
              {ed.frozen ? <>Never changes · {sentWords(ed)}</>
                : problems > 0 ? <><StopOutlined className="prd-stop" aria-hidden /> {problems} {problems === 1 ? "problem" : "problems"} to fix before you can freeze this.</>
                  : "You can still change it."}
            </p>
          </div>
        )}
        {edition.isError && <Alert type="error" title={edition.error.message} />}
        {preflight.isError && <Alert type="error" title={preflight.error.message} />}
        {!editionId && list.isSuccess && (
          <EmptyState title="No production yet" actions={newProduction}>
            A production is a numbered set of documents you give to the other side.
          </EmptyState>
        )}
        {ed && <EntryGrid code={code} edition={ed} preflight={check} selectedId={entryId} onSelect={openEntry} />}
      </div>

      <NewProductionModal code={code} open={dialog === "new"} onClose={() => setDialog(null)}
        onCreated={(p) => { setDialog(addInitial.labels.length ? "add" : null); show({ edition: p.editions[0]?.id ?? null }); }} />
      {dialog === "add" && list.isSuccess && (
        <AddDocumentsModal code={code} open drafts={drafts} editionId={ed && !ed.frozen ? ed.id : null}
          initial={addInitial.labels} version={addInitial.version} existing={existing} onClose={closeAdd}
          onNewProduction={() => setDialog("new")}
          onAdded={(id) => { closeAdd(); if (id !== editionId) show({ edition: id }); }} />
      )}
      {dialog === "sent" && ed?.frozen && production && (
        <RecordSentModal code={code} production={production} edition={ed} onClose={() => setDialog(null)} />
      )}
      {dialog === "freeze" && ed && production && (
        <FreezeModal code={code} production={production} edition={ed} open onClose={() => setDialog(null)} />
      )}
      {dialog && typeof dialog === "object" && ed && (
        <ExportModal code={code} edition={ed} open initial={dialog.export} onClose={() => setDialog(null)} />
      )}
    </Workspace>
  );
}
