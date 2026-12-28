import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PlusOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Skeleton } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { groupsApi, readPartyFilters, writePartyFilters } from "@caseorg/ui/parties/api";
import { EMPTY_PARTY_SELECTION, PartySelectionSelect } from "@caseorg/ui/parties/PartySelections";
import {
  documentsUrl,
  readerUrl,
} from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace, type SidePanel } from "@caseorg/ui/shell/Workspace";
import { useFileDropTarget } from "@caseorg/core-web/features/evidence/fileDropTarget";
import { AddDocumentDrawer } from "./AddDocumentDrawer";
import { AddVersionModal } from "./AddVersionModal";
import { AmendmentCompareModal } from "./AmendmentCompareModal";
import { getRegisterFamily, listRegister } from "./api";
import { DateFilter, HistoricalRegister } from "./HistoricalRegister";
import { PleadingHistoryPage } from "./PleadingHistoryPage";
import { pleadingHistoryUrl, readHistoryWhere } from "./historyText";
import { BarMenu } from "./BarMenu";
import { partyWords, rowKeys, useWidth } from "./courtList";
import { DocumentDetails, documentMenu } from "./DocumentDetails";
import { DocumentSource } from "./DocumentSource";
import { DocumentTable } from "./DocumentTable";
import { DocumentFilers, documentFilerNames } from "./DocumentFilers";
import { PleadingParagraphsPage } from "./PleadingParagraphsPage";
import { RecordEventModal } from "./RecordEventModal";
import { useMenuKit } from "../claims/menuKit";
import { registerRowMenu, type RegisterRowActions } from "./registerMenus";
import type { ProceduralEventRow, RegisterFamilyDetail, RegisterItem, RegisterVersion } from "./types";
import { EditVersionModal } from "./EditVersionModal";
import { RenameDocumentModal } from "./RenameDocumentModal";
import { replyDay, ReplySection, useReplyDates } from "./ReplyDate";
import { DocumentThread, type ThreadLine } from "./DocumentThread";
import { AttachFileModal, type AttachTarget } from "./AttachFileModal";
import { MakeVersionModal } from "./MakeVersionModal";
import { MoveVersionModal } from "./MoveVersionModal";
import { threadLineMenu, type ThreadActions } from "./registerMenus";
import { useCourtDocActions } from "./useCourtDocActions";
import { useReplaceFile } from "@caseorg/core-web/features/evidence/EvidenceTrash";
import type { RegisterDraft } from "./types";
import "./register.css";

const SHORTCUTS = [
  { key: "all", label: "All documents" },
  { key: "pleadings", label: "Pleadings" },
  { key: "applications", label: "Applications" },
  { key: "orders", label: "Orders" },
] as const;

export function DocumentRegisterPage() {
  const { code = "", familyId } = useParams();
  const [params, setParams] = useSearchParams();
  const date = params.get("asOf") ?? "";
  const setAsOf = (value: string) => setParams((current) => {
    const next = new URLSearchParams(current);
    if (value) next.set("asOf", value);
    else next.delete("asOf");
    return next;
  });
  if (familyId && params.get("history")) {
    return <PleadingHistoryPage key={familyId} code={code} familyId={Number(familyId)} where={readHistoryWhere(params)} />;
  }
  if (familyId && params.get("paragraphs")) {
    return <PleadingParagraphsPage key={`${code}-${familyId}`} code={code} familyId={Number(familyId)} />;
  }
  if (date) return <HistoricalRegister code={code} date={date} familyId={familyId ? Number(familyId) : null} onDate={setAsOf} />;
  return <CaseRegister key={code} onDate={setAsOf} />;
}

function CaseRegister({ onDate }: { onDate: (date: string) => void }) {
  const { code = "", familyId: familyIdParam } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const queryClient = useQueryClient();

  const [shortcut, setShortcut] = useListSetting<string>("DocumentRegisterPage:shortcut", "all");
  const [homeClass, setHomeClass] = useListSetting<number | null>("DocumentRegisterPage:homeClass", null);
  const partyFilter = readPartyFilters(searchParams);
  const [search, setSearch] = useListSetting("DocumentRegisterPage:search", "");
  const [attach, setAttach] = useState<AttachTarget | null>(null);
  const [makingDraft, setMakingDraft] = useState<RegisterDraft | null>(null);
  const [movingVersion, setMovingVersion] = useState<RegisterVersion | null>(null);
  const [renameOpen, setRenameOpen] = useState(false);
  const [addVersionRole, setAddVersionRole] = useState<string | undefined>(undefined);
  const [rightTab, setRightTab] = useState("details");
  const [revealCount, setRevealCount] = useState(0);
  const [sourcePage, setSourcePage] = useState(1);
  const [viewVersionId, setViewVersionId] = useState<number | null>(null);
  const [editVersion, setEditVersion] = useState<RegisterVersion | null>(null);
  const [editEvent, setEditEvent] = useState<ProceduralEventRow | null>(null);
  const [serviceVersionId, setServiceVersionId] = useState<number | null>(null);

  const [addOpen, setAddOpen] = useState(false);
  const [versionOpen, setVersionOpen] = useState(false);
  const [eventOpen, setEventOpen] = useState(false);
  const [compareOpen, setCompareOpen] = useState(false);
  // A file dropped on this screen: it goes into Add version while that is open, else opens Add document.
  const [droppedFile, setDroppedFile] = useState<File | null>(null);
  const { message } = App.useApp();

  const prefillEvidence = searchParams.get("register_evidence");
  const prefillCorrespondence = searchParams.get("from_correspondence");
  // ?add=1 opens "Add document" straight away (the Case page's "Add a pleading", or the Add window, which
  // passes the file it was given as state.addFile).
  const openAdd = searchParams.get("add") === "1";
  const addFile: File | undefined = useLocation().state?.addFile;

  useEffect(() => {
    if (prefillEvidence || openAdd) {
      if (addFile) setDroppedFile(addFile);
      setAddOpen(true);
    }
  }, [prefillEvidence, openAdd, addFile]);

  const clearPrefillParams = () => {
    if (["register_evidence", "from_correspondence", "add", "place"].some((k) => searchParams.has(k))) {
      const next = new URLSearchParams(searchParams);
      next.delete("register_evidence");
      next.delete("from_correspondence");
      next.delete("add");
      next.delete("place");
      setSearchParams(next, { replace: true });
    }
  };

  const proceedingsQuery = useQuery({
    queryKey: ["proceedings"],
    queryFn: () => api<Proceeding[]>("proceedings"),
  });
  const parties = useMemo(
    () => proceedingsQuery.data?.find((p) => p.code === code)?.parties ?? [],
    [proceedingsQuery.data, code],
  );

  const groupsQuery = useQuery({
    queryKey: ["party-groups", code],
    queryFn: () => groupsApi.list(code),
    enabled: !!code,
  });

  const registerQuery = useQuery({
    queryKey: ["register", code, shortcut, homeClass, partyFilter, search],
    queryFn: () =>
      listRegister(code, {
        shortcut,
        homeClass,
        parties: partyFilter,
        q: search,
        showHistory: true,
      }),
    enabled: !!code,
  });

  const replies = useReplyDates(code);
  const tools = useListTools(registerQuery.data?.items ?? [], {
    Date: r => r.meaningful_date,
    Document: r => r.display_label,
    Number: r => r.current_version?.evidence?.label,
    Type: r => r.doc_type.name,
    Form: r => r.doc_type.form_number,
    "Filed / sent by": r => documentFilerNames(r).join(", "),
    "Reply and answers": r => {
      const next = replies.byDocument.get(r.id)?.[0];
      return next && replyDay(next);
    },
    Status: r => r.ended?.label ?? r.current_version?.status_label,
  }, "documents");
  const items = tools.rows;
  const selectedId = familyIdParam ? Number(familyIdParam) : items[0]?.id ?? null;

  const detailQuery = useQuery({
    queryKey: ["register-detail", code, selectedId],
    queryFn: () => getRegisterFamily(code, selectedId!),
    enabled: !!code && !!selectedId,
  });

  useEffect(() => {
    setSourcePage(1);
  }, [selectedId]);

  const listRef = useRef<HTMLDivElement>(null);
  const [watch, width] = useWidth();
  const selectedIndex = items.findIndex(item => item.id === selectedId);
  useEffect(() => {
    if (familyIdParam && selectedIndex >= 0) {
      listRef.current?.querySelector("tr.is-selected")?.scrollIntoView({ block: "nearest" });
    }
  }, [familyIdParam, selectedIndex]);

  const hasFilters = shortcut !== "all" || homeClass !== null || search.trim() ||
    partyFilter.party_ids.length || partyFilter.group_ids.length || items.length !== registerQuery.data?.items.length;
  function clearFilters() {
    setShortcut("all");
    setHomeClass(null);
    setSearch("");
    tools.clearFilters();
    setSearchParams(current => writePartyFilters(current, { party_ids: [], group_ids: [] }));
  }

  const selectFamily = (id: number) => {
    // Selecting the same row again should reopen the inspector after hiding it.
    setRevealCount((count) => count + 1);
    navigate({ pathname: documentsUrl(code, id), search: searchParams.toString() });
  };

  // Right-click menus. An action on a document that isn't open yet opens it first, then runs once it has loaded.
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();
  const docActions = useCourtDocActions(code, {
    onDocumentDeleted: (id) => {
      if (id === selectedId) navigate(documentsUrl(code));
    },
  });
  const replace = useReplaceFile(code, () => {
    void detailQuery.refetch();
    docActions.refresh();
  });
  const [pending, setPending] = useState<{ id: number; run: (d: RegisterFamilyDetail) => void } | null>(null);
  const withDoc = (id: number, run: (d: RegisterFamilyDetail) => void) => {
    if (id === selectedId && detailQuery.data?.id === id) run(detailQuery.data);
    else {
      setPending({ id, run });
      selectFamily(id);
    }
  };
  useEffect(() => {
    if (pending && detailQuery.data?.id === pending.id) {
      pending.run(detailQuery.data);
      setPending(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pending, detailQuery.data?.id]);
  const onDetails = (open: () => void) => () => {
    setRightTab("details");
    open();
  };
  const rowActions: RegisterRowActions = {
    select: selectFamily,
    showSource: (id) => withDoc(id, () => {
      setRevealCount((count) => count + 1);
      setRightTab("source");
    }),
    addAmended: (id) => withDoc(id, onDetails(() => { setAddVersionRole("amended"); setVersionOpen(true); })),
    rename: (id) => withDoc(id, onDetails(() => setRenameOpen(true))),
    compare: (id) => withDoc(id, onDetails(() => setCompareOpen(true))),
    recordEvent: (id) => withDoc(id, onDetails(() => setEventOpen(true))),
    worksheet: (id) => {
      const next = new URLSearchParams(searchParams);
      next.set("paragraphs", "1");
      navigate({ pathname: documentsUrl(code, id), search: next.toString() });
    },
    markAsEvidence: (label, version) => void docActions.markAsEvidence(label, version),
    moveInto: (id) =>
      withDoc(id, (d) => {
        const only = d.versions.find((v) => v.is_current) ?? d.versions[0];
        if (only) setMovingVersion(only);
      }),
    deleteDocument: (r) => docActions.deleteDocument(r),
  };
  const onRow = (r: RegisterItem) => {
    const menu = rowMenu.bind(() => registerRowMenu(kit, code, navigate, r, rowActions));
    return {
      ...menu, ...rowKeys(() => selectFamily(r.id), menu.onKeyDown),
      onClick: () => selectFamily(r.id), "aria-selected": r.id === selectedId,
    };
  };

  // The lines of a document's thread (its versions, drafts and files), for the document with this id.
  const threadActionsFor = (doc: { id: number; display_label: string }): ThreadActions => ({
    view: (line) =>
      withDoc(doc.id, () => {
        const v = line.kind === "draft" ? null : line.version;
        if (v && line.kind === "version" && v.evidence?.label) {
          setViewVersionId(v.id);
          setSourcePage(1);
          setRightTab("source");
        } else {
          const f = line.kind === "draft" ? line.draft.file : line.kind === "file" ? line.file.file : null;
          if (f) navigate(readerUrl(code, f.label, f.version ?? 1, 1));
        }
      }),
    openFile: (label, version) => navigate(readerUrl(code, label, version ?? 1, 1)),
    editVersion: (v) => withDoc(doc.id, () => setEditVersion(v)),
    makeCurrent: (v) => void docActions.makeCurrent(doc, v),
    addFile: (v) => withDoc(doc.id, () => setAttach({ kind: "file", version: v })),
    addDraft: (besideVersionId) => withDoc(doc.id, () => setAttach({ kind: "draft", besideVersionId })),
    makeVersion: (d) => withDoc(doc.id, () => setMakingDraft(d)),
    moveVersion: (v) => withDoc(doc.id, () => setMovingVersion(v)),
    recordService: (v) =>
      withDoc(doc.id, onDetails(() => {
        setEditEvent(null);
        setServiceVersionId(v.id);
        setEventOpen(true);
      })),
    replaceFile: (label) => replace.choose(label),
    markAsEvidence: (label, version) => void docActions.markAsEvidence(label, version),
    deleteLine: (line) =>
      line.kind === "version"
        ? docActions.deleteVersion(doc, line.version)
        : line.kind === "draft"
          ? docActions.deleteDraft(doc, line.draft)
          : docActions.deleteFile(doc, line.file),
  });
  const bindThreadMenu = (doc: { id: number; display_label: string }) => (line: ThreadLine) =>
    rowMenu.bind(() => threadLineMenu(kit, line, threadActionsFor(doc)));
  const openThreadLine = (doc: { id: number; display_label: string }) => (line: ThreadLine) =>
    threadActionsFor(doc).view(line);

  const activeDetail: RegisterFamilyDetail | undefined = detailQuery.isSuccess ? detailQuery.data : undefined;
  // Another document shows its own default version.
  useEffect(() => setViewVersionId(null), [selectedId]);

  useFileDropTarget({
    title: versionOpen && activeDetail ? `Add a version of ${activeDetail.display_label}` : "Add a court document",
    detail: versionOpen ? "The file goes into the open Add version form." : "Opens Add document with this file chosen.",
    onFiles: (files) => {
      setDroppedFile(files[0]);
      if (files.length > 1) void message.info("Court documents are added one at a time: the first file was used.");
      if (!versionOpen) setAddOpen(true);
    },
  });
  const currentVer: RegisterVersion | undefined =
    activeDetail?.versions.find((v) => v.is_current) ?? activeDetail?.versions[0];
  // The file to show: the current version's, or (when it is paper only) the newest earlier version that has one.
  const hasFile = (v?: RegisterVersion) => !!(v?.evidence?.label && v.evidence.version);
  const filedVersions = [...(activeDetail?.versions ?? [])]
    .filter((v) => hasFile(v))
    .sort((a, b) => b.version_number - a.version_number);
  // The version chosen to view (History → View, or the Source tab's picker), else the default below.
  const chosenVer = filedVersions.find((v) => v.id === viewVersionId);
  const defaultFileVer = hasFile(currentVer) ? currentVer : filedVersions[0];
  const fileVer = chosenVer ?? defaultFileVer;
  const readerFile = (rightTab === "source" ? fileVer : defaultFileVer)?.evidence;

  const rightPanel: SidePanel = !selectedId
    ? { title: "Document details", content: <p className="court-note">Choose a document to see its details.</p> }
    : detailQuery.isPending
      ? { title: "Document details", content: <Skeleton active className="court-pad" /> }
      : detailQuery.isError
        ? { title: "Document details", content: <Alert className="court-pad" type="error" showIcon title={detailQuery.error.message} /> }
        : activeDetail
          ? {
              label: activeDetail.display_label,
              activeTab: rightTab,
              onTabChange: setRightTab,
              menu: documentMenu(activeDetail, currentVer, {
                ...rowActions,
                addDraft: () => setAttach({ kind: "draft", besideVersionId: currentVer?.id ?? null }),
                history: () => navigate(pleadingHistoryUrl(code, activeDetail.id)),
                reader: readerFile?.label
                  ? () => navigate(readerUrl(code, readerFile.label!, readerFile.version, rightTab === "source" ? sourcePage : 1))
                  : undefined,
                remove: () => docActions.deleteDocument(activeDetail),
              }),
              tabs: [
                {
                  key: "details",
                  label: "Details",
                  children: (
                    <DocumentDetails
                      code={code}
                      doc={activeDetail}
                      currentVer={currentVer}
                      fileVer={defaultFileVer}
                      actions={rowActions}
                      filers={
                        <DocumentFilers key={activeDetail.id} code={code} document={activeDetail}
                          parties={parties} groups={groupsQuery.data ?? []} />
                      }
                      thread={
                        <DocumentThread
                          ended={Boolean(activeDetail.ended)}
                          versions={activeDetail.versions}
                          drafts={activeDetail.drafts}
                          files={activeDetail.version_files}
                          onOpen={openThreadLine(activeDetail)}
                          bindMenu={bindThreadMenu(activeDetail)}
                          onMenu={(line, button) => rowMenu.openAtButton(button, threadLineMenu(kit, line, threadActionsFor(activeDetail)))}
                        />
                      }
                      reply={<ReplySection key={activeDetail.id} code={code} doc={activeDetail} parties={parties} replies={replies} />}
                      onEditEvent={(event) => {
                        setEditEvent(event);
                        setEventOpen(true);
                      }}
                    />
                  ),
                },
                {
                  key: "source",
                  label: "Source",
                  children: (
                    <DocumentSource code={code} fileVer={fileVer} currentVer={currentVer} versions={filedVersions}
                      chosen={!!chosenVer} page={sourcePage} onPage={setSourcePage}
                      onVersion={(id) => {
                        setViewVersionId(id);
                        setSourcePage(1);
                      }} />
                  ),
                },
              ],
            }
          : { title: "Document details", content: null };

  const setParties = (value: typeof partyFilter) => setSearchParams((current) => writePartyFilters(current, value));
  const total = registerQuery.data?.shortcuts.all ?? 0;
  const undated = items.filter((r) => !r.meaningful_date).length;

  return (
    <>
      <Workspace
        id="court-documents"
        right={rightPanel}
        reveal={{ right: revealCount }}
        limits={{ right: { def: 348, min: 300, max: 720 } }}
      >
        <PageHeader title="Documents"
          sub={registerQuery.data ? `${total} court ${total === 1 ? "document" : "documents"}${undated ? ` · ${undated} without a date` : ""}` : undefined}
          actions={<Button icon={<PlusOutlined aria-hidden />} onClick={() => setAddOpen(true)}>Add document</Button>} />
        <PageTabs>
          <ViewTabs label="Court documents" controls="court-documents" active={homeClass === null ? shortcut : ""}
            onSelect={(key) => {
              setShortcut(key);
              setHomeClass(null);
            }}
            tabs={SHORTCUTS.map((s) => ({ key: s.key, label: s.label, count: registerQuery.data?.shortcuts[s.key] }))} />
        </PageTabs>
        <div className="court-page">
          <FilterBar label="Document filters"
            search={{ value: search, onChange: setSearch, label: "Search court documents", placeholder: "Title, form or CD number" }}
            fields={[{
              key: "class", label: "Class", section: "BC Supreme Court classes", multiple: false,
              options: (registerQuery.data?.classes ?? []).map((c) => ({ value: String(c.id), label: `${c.id}. ${c.label}`, count: c.count })),
            }]}
            value={{ class: homeClass === null ? [] : [String(homeClass)] }}
            onChange={(next) => {
              setHomeClass(Number(next.class?.[0]) || null);
              setShortcut("all");
            }}
            pills={partyFilter.party_ids.length + partyFilter.group_ids.length ? [{
              key: "party", text: `Party: ${partyWords(partyFilter, parties, groupsQuery.data ?? [])}`,
              onRemove: () => setParties(EMPTY_PARTY_SELECTION),
            }] : []}
            onClearAll={clearFilters}
            trailing={<>
              <BarMenu label="Party">
                <PartySelectionSelect includeRemoved label="Filter by parties or groups" placeholder="Parties or groups"
                  parties={parties} groups={groupsQuery.data ?? []} value={partyFilter} onChange={setParties} />
              </BarMenu>
              <BarMenu label="As of" name="Show the documents as of a date"><DateFilter date="" onDate={onDate} /></BarMenu>
              {tools.controls}
            </>} />
          {activeDetail && registerQuery.isSuccess && selectedIndex < 0 && !!hasFilters && (
            <div className="court-hidden" role="status">
              <span>{activeDetail.display_label} is hidden by the current filters.</span>
              <Button type="link" size="small" onClick={clearFilters}>Clear filters</Button>
            </div>
          )}
          <div className="court-list" id="court-documents" ref={listRef} data-court-list role="region" aria-label="Court documents">
            <div ref={watch}>
              {registerQuery.isPending ? <Skeleton active className="court-pad" /> : registerQuery.isError ? (
                <Alert className="court-pad" type="error" showIcon title={registerQuery.error.message} />
              ) : items.length === 0 ? (
                hasFilters ? (
                  <EmptyState title="No documents match these filters" actions={<Button onClick={clearFilters}>Clear filters</Button>} />
                ) : (
                  <EmptyState title="No court documents yet"
                    actions={<Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setAddOpen(true)}>Add first document</Button>}>
                    Pleadings, applications, orders and other court papers are kept here with their versions.
                  </EmptyState>
                )
              ) : (
                <DocumentTable code={code} replies={replies} items={items} width={width} selectedId={selectedId} heading={tools.heading} onRow={onRow}
                  thread={(r) => (
                    <DocumentThread versions={r.history} drafts={r.drafts} files={r.version_files} hideCurrent
                      onOpen={openThreadLine(r)} bindMenu={bindThreadMenu(r)} />
                  )} />
              )}
            </div>
          </div>
        </div>
      </Workspace>
      {rowMenu.menu}
      {replace.element}

      <AddDocumentDrawer
        code={code}
        open={addOpen}
        droppedFile={droppedFile}
        onClose={() => {
          setAddOpen(false);
          setDroppedFile(null);
          clearPrefillParams();
        }}
        parties={parties}
        existingFamilies={items}
        prefillEvidence={prefillEvidence}
        prefillCorrespondence={prefillCorrespondence}
        onCreated={(created) => {
          clearPrefillParams();
          queryClient.setQueryData(["register-detail", code, created.id], created);
          setRightTab("details");
          navigate(documentsUrl(code, created.id));
        }}
      />

      {activeDetail && (
        <>
          <AddVersionModal
            code={code}
            family={activeDetail}
            open={versionOpen}
            droppedFile={droppedFile}
            initialRole={addVersionRole}
            onClose={() => {
              setVersionOpen(false);
              setDroppedFile(null);
              setAddVersionRole(undefined);
            }}
            onSaved={(updated) => docActions.refresh(updated)}
          />
          <RenameDocumentModal
            code={code}
            family={activeDetail}
            open={renameOpen}
            onClose={() => setRenameOpen(false)}
            onSaved={(updated) => {
              queryClient.setQueryData(["register-detail", code, updated.id], updated);
              void queryClient.invalidateQueries({ queryKey: ["register", code] });
            }}
          />
          <AttachFileModal code={code} family={activeDetail} target={attach} onClose={() => setAttach(null)}
            onSaved={(updated) => docActions.refresh(updated)} />
          <MakeVersionModal code={code} family={activeDetail} draft={makingDraft} onClose={() => setMakingDraft(null)}
            onSaved={(updated) => docActions.refresh(updated)} />
          <MoveVersionModal code={code} family={activeDetail} version={movingVersion} onClose={() => setMovingVersion(null)}
            onMoved={(target) => {
              message.success(`Moved to ${target.display_label}`);
              docActions.refresh(target);
              void queryClient.invalidateQueries({ queryKey: ["register-detail", code, activeDetail.id] });
              selectFamily(target.id);
            }} />
          <EditVersionModal
            code={code}
            family={activeDetail}
            version={editVersion}
            onClose={() => setEditVersion(null)}
            onSaved={(updated) => docActions.refresh(updated)}
          />
          <RecordEventModal
            code={code}
            family={activeDetail}
            open={eventOpen}
            editing={editEvent}
            presetVersionId={serviceVersionId}
            onClose={() => {
              setEventOpen(false);
              setEditEvent(null);
              setServiceVersionId(null);
            }}
            parties={parties}
            onSaved={(updated) => {
              if (updated) queryClient.setQueryData(["register-detail", code, updated.id], updated);
            }}
          />
          {activeDetail.versions.length >= 2 && (
            <AmendmentCompareModal
              code={code}
              family={activeDetail}
              open={compareOpen}
              onClose={() => setCompareOpen(false)}
              onConfirmed={(result) => {
                queryClient.setQueryData(["register-detail", code, result.family.id], result.family);
              }}
            />
          )}
        </>
      )}
    </>
  );
}
