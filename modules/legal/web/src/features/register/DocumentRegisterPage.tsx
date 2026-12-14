import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import {
  BranchesOutlined,
  ClockCircleOutlined,
  FileSearchOutlined,
  MailOutlined,
  PlusOutlined,
  SearchOutlined,
} from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, Select, Skeleton, Table } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { groupsApi, readPartyFilters, writePartyFilters } from "@caseorg/ui/parties/api";
import { PartySelectionSelect } from "@caseorg/ui/parties/PartySelections";
import {
  courtTimelineUrl,
  documentsUrl,
  readerUrl,
} from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace, type SidePanel } from "@caseorg/ui/shell/Workspace";
import { SourceViewer } from "@caseorg/viewers/source/SourceViewer";
import { useFileDropTarget } from "@caseorg/core-web/features/evidence/fileDropTarget";
import { AddDocumentDrawer } from "./AddDocumentDrawer";
import { AddVersionModal } from "./AddVersionModal";
import { AmendmentCompareModal } from "./AmendmentCompareModal";
import { getRegisterFamily, listRegister } from "./api";
import { DocumentDetails } from "./DocumentDetails";
import { DocumentFilers, documentFilerNames } from "./DocumentFilers";
import { PleadingWorksheetModal } from "./PleadingWorksheetModal";
import { RecordEventModal } from "./RecordEventModal";
import { useMenuKit } from "../claims/menuKit";
import { registerRowMenu, type RegisterRowActions } from "./registerMenus";
import { ReviewQueuePanel } from "./ReviewQueuePanel";
import type { ProceduralEventRow, RegisterFamilyDetail, RegisterItem, RegisterVersion } from "./types";
import { EditVersionModal } from "./EditVersionModal";
import { RenameDocumentModal } from "./RenameDocumentModal";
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
  const { code } = useParams();
  return <CaseRegister key={code} />;
}

function CaseRegister() {
  const { code = "", familyId: familyIdParam } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const queryClient = useQueryClient();

  const [activeView, setActiveView] = useState<"register" | "review-queue">("register");
  const [shortcut, setShortcut] = useState<string>("all");
  const [homeClass, setHomeClass] = useState<number | null>(null);
  const partyFilter = readPartyFilters(searchParams);
  const [search, setSearch] = useState("");
  const [asOf, setAsOf] = useState("");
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
  const [pleadingOpen, setPleadingOpen] = useState(false);
  const [compareOpen, setCompareOpen] = useState(false);
  // A file dropped on this screen: it goes into Add version while that is open, else opens Add document.
  const [droppedFile, setDroppedFile] = useState<File | null>(null);
  const { message } = App.useApp();

  const prefillEvidence = searchParams.get("register_evidence");
  const prefillCorrespondence = searchParams.get("from_correspondence");
  // ?add=1 opens "Add document" straight away (the Case page's "Add a pleading").
  const openAdd = searchParams.get("add") === "1";

  useEffect(() => {
    if (prefillEvidence || openAdd) {
      setAddOpen(true);
    }
  }, [prefillEvidence, openAdd]);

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
    queryKey: ["register", code, shortcut, homeClass, partyFilter, search, asOf],
    queryFn: () =>
      listRegister(code, {
        shortcut,
        homeClass,
        parties: partyFilter,
        q: search,
        showHistory: true,
        asOf: asOf || null,
      }),
    enabled: !!code,
  });

  const openReviewCount = registerQuery.data?.open_review_count ?? 0;
  const effectiveAsOf = asOf || registerQuery.data?.as_of || "";

  const items = registerQuery.data?.items ?? [];
  const selectedId = familyIdParam ? Number(familyIdParam) : items[0]?.id ?? null;

  const detailQuery = useQuery({
    queryKey: ["register-detail", code, selectedId],
    queryFn: () => getRegisterFamily(code, selectedId!),
    enabled: !!code && !!selectedId,
  });

  useEffect(() => {
    setSourcePage(1);
  }, [selectedId]);

  const datedItems = useMemo(() => items.filter((i) => i.meaningful_date), [items]);
  const undatedItems = useMemo(() => items.filter((i) => !i.meaningful_date), [items]);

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
    worksheet: (id) => withDoc(id, onDetails(() => setPleadingOpen(true))),
    markAsEvidence: (label, version) => void docActions.markAsEvidence(label, version),
    moveInto: (id) =>
      withDoc(id, (d) => {
        const only = d.versions.find((v) => v.is_current) ?? d.versions[0];
        if (only) setMovingVersion(only);
      }),
    deleteDocument: (r) => docActions.deleteDocument(r),
  };
  const onRow = (r: RegisterItem) => ({
    onClick: () => selectFamily(r.id),
    style: { cursor: "pointer" },
    ...rowMenu.bind(() => registerRowMenu(kit, code, navigate, r, rowActions)),
  });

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

  const columns: ColumnsType<RegisterItem> = [
    {
      title: "Date",
      key: "date",
      width: 112,
      render: (_, r) =>
        r.meaningful_date ? (
          <div className="reg-date-cell">
            <span className="num">{r.meaningful_date}</span>
            <span className="reg-date-kind">{r.date_kind_label}</span>
          </div>
        ) : (
          <span className="muted">Undated</span>
      ),
    },
    {
      title: "Document",
      key: "document",
      render: (_, r) => (
        <div className="reg-title-cell">
          <span className="reg-title-main">{r.display_label}</span>
          {(r.short_name || (r.other_names ?? []).length > 0) && (
            <span className="muted" style={{ fontSize: 12 }}>
              Also: {[r.short_name, ...(r.other_names ?? [])].filter(Boolean).join(" · ")}
            </span>
          )}
          <div className="reg-badges">
            {r.doc_type.form_number && <span className="reg-pill">Form {r.doc_type.form_number}</span>}
            {r.earlier_version_count > 0 && (
              <span className="reg-pill">
                <BranchesOutlined /> {r.earlier_version_count} earlier version{r.earlier_version_count === 1 ? "" : "s"}
              </span>
            )}
            {r.served_recipient_count > 0 && (
              <span className="reg-pill reg-pill-accent">Served ({r.served_recipient_count})</span>
            )}
            {r.has_correspondence && (
              <span className="reg-pill">
                <MailOutlined /> Correspondence
              </span>
            )}
            {r.is_paper_only && <span className="reg-pill reg-pill-warn">Paper only</span>}
            {r.current_version?.evidence?.label && (
              <span className="mono muted">{r.current_version.evidence.label}</span>
            )}
          </div>
        </div>
      ),
    },
    {
      title: "Type",
      key: "type",
      width: 180,
      render: (_, r) => (
        <div className="reg-title-cell" title={`Class ${r.home_class}: ${r.home_class_label}`}>
          <span>{r.doc_type.name}</span>
          <span className="reg-date-kind">Class {r.home_class}</span>
        </div>
      ),
    },
    {
      title: "Filed / sent by",
      key: "party",
      width: 140,
      render: (_, r) => documentFilerNames(r).join(", ") || <span className="muted">—</span>,
    },
    {
      title: "Status",
      key: "status",
      width: 96,
      // As of a past date the shown version was the one in force then; its present-day
      // status (e.g. Superseded) would misdescribe it.
      render: (_, r) =>
        asOf && r.current_version ? <span>In force</span> : <span>{r.current_version?.status_label ?? "—"}</span>,
    },
  ];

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

  const leftPanel: SidePanel = {
    title: "Case documents",
    extra: (
      <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setAddOpen(true)}>
        Add
      </Button>
    ),
    content: (
      <>
        <PanelSection title="Views">
          {SHORTCUTS.map((s) => (
            <ListRow
              key={s.key}
              selected={activeView === "register" && shortcut === s.key && homeClass === null}
              onClick={() => {
                setActiveView("register");
                setShortcut(s.key);
                setHomeClass(null);
              }}
              title={s.label}
              trailing={<span className="num">{registerQuery.data?.shortcuts[s.key] ?? 0}</span>}
            />
          ))}
          <ListRow
            selected={activeView === "review-queue"}
            onClick={() => setActiveView("review-queue")}
            title="Review queue"
            trailing={
              openReviewCount > 0 ? (
                <span className="reg-nav-badge num">{openReviewCount}</span>
              ) : (
                <span className="num muted">0</span>
              )
            }
          />
          <ListRow
            onClick={() => navigate(courtTimelineUrl(code))}
            title={
              <>
                <ClockCircleOutlined style={{ marginRight: 6 }} />
                Court process timeline
              </>
            }
          />
        </PanelSection>

        <PanelSection title="BC Supreme Court classes" count={8}>
          {(registerQuery.data?.classes ?? []).map((c) => (
            <ListRow
              key={c.id}
              selected={activeView === "register" && homeClass === c.id}
              onClick={() => {
                setActiveView("register");
                setHomeClass(homeClass === c.id ? null : c.id);
                setShortcut("all");
              }}
              title={
                <span title={`${c.id}. ${c.label}`}>
                  <span className="muted num" style={{ marginRight: 6 }}>
                    {c.id}.
                  </span>
                  {c.label}
                </span>
              }
              trailing={<span className="num">{c.count}</span>}
            />
          ))}
        </PanelSection>

        <PanelSection title="Filters">
          <div style={{ display: "grid", gap: 8 }}>
            <PartySelectionSelect
              size="small"
              includeRemoved
              label="Filter by parties or groups"
              placeholder="Filter by parties or groups"
              parties={parties}
              groups={groupsQuery.data ?? []}
              value={partyFilter}
              onChange={(value) => setSearchParams((current) => writePartyFilters(current, value))}
            />
          </div>
        </PanelSection>

      </>
    ),
  };

  const centrePanel =
    activeView === "review-queue" ? (
      <ReviewQueuePanel
        code={code}
        onOpenFamily={(fid) => {
          setActiveView("register");
          selectFamily(fid);
        }}
      />
    ) : (
      <div className="reg-centre">
        <Toolbar>
          {activeDetail && <RecordLinks code={code} source={`document:${activeDetail.id}`} />}
          <strong style={{ whiteSpace: "nowrap" }}>Document register</strong>
          <span className="muted num" style={{ whiteSpace: "nowrap" }}>
            {registerQuery.data
              ? `${registerQuery.data.dated_count} dated · ${registerQuery.data.undated_count} undated`
              : ""}
          </span>
          <span className="toolbar-spacer" />
          <label className="reg-asof-wrap">
            <span>As of</span>
            <input
              type="date"
              className="reg-asof-input"
              aria-label="As of date"
              value={asOf}
              onChange={(e) => setAsOf(e.target.value)}
            />
            {asOf && (
              <Button size="small" onClick={() => setAsOf("")}>
                Current
              </Button>
            )}
          </label>
          <Input
            size="small"
            allowClear
            prefix={<SearchOutlined />}
            placeholder="Search title, form, CD-number…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{ maxWidth: 210 }}
          />
        </Toolbar>

        {effectiveAsOf && (
          <div className="reg-asof-banner">
            <span>
              Viewing register as of <strong className="num">{effectiveAsOf}</strong>
            </span>
            <Button size="small" type="link" style={{ padding: 0, height: "auto" }} onClick={() => setAsOf("")}>
              Return to current
            </Button>
          </div>
        )}

        <div className="reg-scroll">
        {registerQuery.isPending ? (
          <Skeleton active style={{ padding: 16 }} />
        ) : registerQuery.isError ? (
          <Alert style={{ margin: 16 }} type="error" showIcon title={registerQuery.error.message} />
        ) : items.length === 0 ? (
          <div style={{ padding: 24 }}>
            <p style={{ marginTop: 0 }}>No documents match the current filter.</p>
            <Button type="primary" size="small" icon={<PlusOutlined />} onClick={() => setAddOpen(true)}>
              Add first document
            </Button>
          </div>
        ) : (
          <div className="reg-table-wrap">
            {datedItems.length > 0 && (
              <Table
                size="small"
                pagination={false}
                rowKey="id"
                columns={columns}
                dataSource={datedItems}
                scroll={{ x: 700 }}
                tableLayout="fixed"
                rowClassName={(r) => (r.id === selectedId ? "reg-row-selected" : "")}
                onRow={onRow}
                expandable={{
                  expandedRowRender: (r: RegisterItem) => (
                    <DocumentThread
                      versions={r.history}
                      drafts={r.drafts}
                      files={r.version_files}
                      hideCurrent
                      onOpen={openThreadLine(r)}
                      bindMenu={bindThreadMenu(r)}
                    />
                  ),
                  rowExpandable: (r: RegisterItem) =>
                    r.history.length > 1 || (r.drafts ?? []).length > 0 || (r.version_files ?? []).length > 0,
                }}
              />
            )}

            {undatedItems.length > 0 && (
              <div style={{ marginTop: datedItems.length > 0 ? 12 : 0 }}>
                <div className="reg-group-head">
                  Undated ({undatedItems.length}) <span className="muted">· filing or document date not yet recorded</span>
                </div>
                <Table
                  size="small"
                  pagination={false}
                  showHeader={datedItems.length === 0}
                  rowKey="id"
                  columns={columns}
                  dataSource={undatedItems}
                  scroll={{ x: 700 }}
                tableLayout="fixed"
                  rowClassName={(r) => (r.id === selectedId ? "reg-row-selected" : "")}
                  onRow={onRow}
                expandable={{
                  expandedRowRender: (r: RegisterItem) => (
                    <DocumentThread
                      versions={r.history}
                      drafts={r.drafts}
                      files={r.version_files}
                      hideCurrent
                      onOpen={openThreadLine(r)}
                      bindMenu={bindThreadMenu(r)}
                    />
                  ),
                  rowExpandable: (r: RegisterItem) =>
                    r.history.length > 1 || (r.drafts ?? []).length > 0 || (r.version_files ?? []).length > 0,
                }}
                />
              </div>
            )}
          </div>
        )}
      </div>
    </div>
    );

  const rightPanel: SidePanel = !selectedId
    ? {
        title: "Document details",
        content: <div className="reg-detail-pad muted">Select a document from the register to inspect it.</div>,
      }
    : detailQuery.isPending
      ? {
          title: "Document details",
          content: <Skeleton active style={{ padding: 12 }} />,
        }
      : detailQuery.isError
        ? {
            title: "Document details",
            content: <Alert style={{ margin: 12 }} type="error" showIcon title={detailQuery.error.message} />,
          }
        : activeDetail
          ? {
              label: activeDetail.display_label,
              activeTab: rightTab,
              onTabChange: setRightTab,
              extra: readerFile?.label ? (
                <Button
                  size="small"
                  className="reg-reader"
                  aria-label="Full reader"
                  title="Full reader"
                  icon={<FileSearchOutlined />}
                  onClick={() =>
                    navigate(readerUrl(code, readerFile.label!, readerFile.version, rightTab === "source" ? sourcePage : 1))
                  }
                >
                  <span className="reg-reader-label">Full reader</span>
                </Button>
              ) : null,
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
                          versions={activeDetail.versions}
                          drafts={activeDetail.drafts}
                          files={activeDetail.version_files}
                          onOpen={openThreadLine(activeDetail)}
                          bindMenu={bindThreadMenu(activeDetail)}
                          onMenu={(line, button) => rowMenu.openAtButton(button, threadLineMenu(kit, line, threadActionsFor(activeDetail)))}
                        />
                      }
                      onAddDraft={() => setAttach({ kind: "draft", besideVersionId: currentVer?.id ?? null })}
                      onEditEvent={(event) => {
                        setEditEvent(event);
                        setEventOpen(true);
                      }}
                      onDelete={() => docActions.deleteDocument(activeDetail)}
                    />
                  ),
                },
                {
                  key: "source",
                  label: "Source",
                  children:
                    fileVer?.evidence?.label && fileVer.evidence.version ? (
                      <div className="reg-source">
                        {filedVersions.length > 1 && (
                          <div className="src-note" role="group" aria-label="Version to view">
                            <span>Viewing</span>
                            <Select
                              size="small"
                              aria-label="Version to view"
                              style={{ flex: "1 1 260px", minWidth: 0 }}
                              value={fileVer.id}
                              onChange={(id) => {
                                setViewVersionId(id);
                                setSourcePage(1);
                              }}
                              options={filedVersions.map((v) => ({
                                value: v.id,
                                label: `v${v.version_number} · ${v.role_label}${v.is_current ? " (current)" : ""}${
                                  v.meaningful_date ? ` · ${v.meaningful_date}` : ""
                                }`,
                              }))}
                            />
                          </div>
                        )}
                        {fileVer !== currentVer && !chosenVer && (
                          <div className="src-note" role="note">
                            <span>
                              Showing v{fileVer.version_number} ({fileVer.role_label}
                              {fileVer.meaningful_date ? `, ${fileVer.meaningful_date}` : ""}). The current version
                              {currentVer ? ` v${currentVer.version_number}` : ""} is paper only.
                            </span>
                          </div>
                        )}
                        <div style={{ flex: 1, minHeight: 0 }}>
                          <SourceViewer
                            key={fileVer.id}
                            code={code}
                            label={fileVer.evidence.label}
                            version={fileVer.evidence.version}
                            kind={fileVer.evidence.kind ?? "pdf"}
                            page={sourcePage}
                            onPageChange={setSourcePage}
                          />
                        </div>
                      </div>
                    ) : (
                      <div className="reg-detail-pad muted">
                        <span>No version of this document has a viewable digital file. Use <b>Add amended version</b>, or open
                          a version’s menu and choose <b>Add a file</b> to attach a copy.</span>
                      </div>
                    ),
                },
              ],
            }
          : { title: "Document details", content: null };

  return (
    <>
      <Workspace
        id="register"
        left={leftPanel}
        right={rightPanel}
        reveal={{ right: revealCount }}
        limits={{ left: { def: 248, min: 200, max: 360 }, right: { def: 430, min: 300, max: 720 } }}
      >
        {centrePanel}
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
          {currentVer && (
            <PleadingWorksheetModal
              code={code}
              family={activeDetail}
              version={currentVer}
              parties={parties}
              open={pleadingOpen}
              onClose={() => setPleadingOpen(false)}
            />
          )}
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
