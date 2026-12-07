import {
  BranchesOutlined,
  CalendarOutlined,
  ClockCircleOutlined,
  DiffOutlined,
  FileTextOutlined,
  MailOutlined,
  PlusOutlined,
  SearchOutlined,
} from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Select, Skeleton, Table } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import {
  correspondenceUrl,
  courtTimelineUrl,
  documentsUrl,
  evidenceUrl,
  readerUrl,
} from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection, Prop, PropertyList, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace, type SidePanel } from "@caseorg/ui/shell/Workspace";
import { SourceViewer } from "@caseorg/viewers/source/SourceViewer";
import { AddDocumentDrawer } from "./AddDocumentDrawer";
import { AddVersionModal } from "./AddVersionModal";
import { AmendmentCompareModal } from "./AmendmentCompareModal";
import { getRegisterFamily, listRegister } from "./api";
import { PleadingWorksheetModal } from "./PleadingWorksheetModal";
import { RecordEventModal } from "./RecordEventModal";
import { useMenuKit } from "../claims/menuKit";
import { registerRowMenu, type RegisterRowActions } from "./registerMenus";
import { ReviewQueuePanel } from "./ReviewQueuePanel";
import type { RegisterFamilyDetail, RegisterItem, RegisterVersion } from "./types";
import "./register.css";

const SHORTCUTS = [
  { key: "all", label: "All documents" },
  { key: "pleadings", label: "Pleadings" },
  { key: "applications", label: "Applications" },
  { key: "orders", label: "Orders" },
  { key: "correspondence", label: "Correspondence" },
] as const;

export function DocumentRegisterPage() {
  const { code = "", familyId: familyIdParam } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const queryClient = useQueryClient();

  const [activeView, setActiveView] = useState<"register" | "review-queue">("register");
  const [shortcut, setShortcut] = useState<string>("all");
  const [homeClass, setHomeClass] = useState<number | null>(null);
  const [partyId, setPartyId] = useState<number | null>(null);
  const [search, setSearch] = useState("");
  const [asOf, setAsOf] = useState("");
  const [showHistory, setShowHistory] = useState(false);
  const [rightTab, setRightTab] = useState("details");
  const [sourcePage, setSourcePage] = useState(1);

  const [addOpen, setAddOpen] = useState(false);
  const [versionOpen, setVersionOpen] = useState(false);
  const [eventOpen, setEventOpen] = useState(false);
  const [pleadingOpen, setPleadingOpen] = useState(false);
  const [compareOpen, setCompareOpen] = useState(false);

  const prefillEvidence = searchParams.get("register_evidence");
  const prefillCorrespondence = searchParams.get("from_correspondence");

  useEffect(() => {
    if (prefillEvidence) {
      setAddOpen(true);
    }
  }, [prefillEvidence]);

  const clearPrefillParams = () => {
    if (searchParams.has("register_evidence") || searchParams.has("from_correspondence")) {
      const next = new URLSearchParams(searchParams);
      next.delete("register_evidence");
      next.delete("from_correspondence");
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

  const registerQuery = useQuery({
    queryKey: ["register", code, shortcut, homeClass, partyId, search, showHistory, asOf],
    queryFn: () =>
      listRegister(code, {
        shortcut,
        homeClass,
        partyId,
        q: search,
        showHistory,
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
    navigate(documentsUrl(code, id));
  };

  // Row context menu. A tool chosen for another document opens once that document has loaded.
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();
  type Tool = "source" | "versions" | "compare" | "event" | "worksheet";
  const [pendingTool, setPendingTool] = useState<{ id: number; tool: Tool } | null>(null);
  const openTool = (tool: Tool) => {
    if (tool === "source") {
      setRightTab("source");
    } else {
      setRightTab("details");
      if (tool === "versions") setVersionOpen(true);
      if (tool === "compare") setCompareOpen(true);
      if (tool === "event") setEventOpen(true);
      if (tool === "worksheet") setPleadingOpen(true);
    }
  };
  const toolFor = (tool: Tool) => (id: number) => {
    if (id === selectedId && detailQuery.data?.id === id) openTool(tool);
    else {
      setPendingTool({ id, tool });
      selectFamily(id);
    }
  };
  useEffect(() => {
    if (pendingTool && detailQuery.data?.id === pendingTool.id) {
      openTool(pendingTool.tool);
      setPendingTool(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingTool, detailQuery.data?.id]);
  const rowActions: RegisterRowActions = {
    select: selectFamily,
    showSource: toolFor("source"),
    versions: toolFor("versions"),
    compare: toolFor("compare"),
    recordEvent: toolFor("event"),
    worksheet: toolFor("worksheet"),
  };
  const onRow = (r: RegisterItem) => ({
    onClick: () => selectFamily(r.id),
    style: { cursor: "pointer" },
    ...rowMenu.bind(() => registerRowMenu(kit, code, navigate, r, rowActions)),
  });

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
          <div className="reg-badges">
            {r.doc_type.form_number && <span className="reg-pill">Form {r.doc_type.form_number}</span>}
            {r.earlier_version_count > 0 && (
              <span className="reg-pill">
                <BranchesOutlined /> {r.earlier_version_count} earlier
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
          {showHistory && r.history.some((h) => h.id !== r.current_version?.id) && (
            <div className="reg-history-sub" onClick={(e) => e.stopPropagation()}>
              {r.history.filter((h) => h.id !== r.current_version?.id).map((h) => (
                <div key={h.id} className="reg-history-row">
                  <span>
                    v{h.version_number} · {h.role_label} ({h.status_label})
                    {h.evidence?.label ? ` · ${h.evidence.label}` : ""}
                  </span>
                  <span className="num muted">{h.meaningful_date ?? "Undated"}</span>
                </div>
              ))}
            </div>
          )}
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
      title: "Party",
      key: "party",
      width: 120,
      render: (_, r) => (r.party ? <span>{r.party.name}</span> : <span className="muted">—</span>),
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

  const activeDetail: RegisterFamilyDetail | undefined = detailQuery.data;
  const currentVer: RegisterVersion | undefined =
    activeDetail?.versions.find((v) => v.is_current) ?? activeDetail?.versions[0];
  // The file to show: the current version's, or (when it is paper only) the newest earlier version that has one.
  const hasFile = (v?: RegisterVersion) => !!(v?.evidence?.label && v.evidence.version);
  const fileVer: RegisterVersion | undefined = hasFile(currentVer)
    ? currentVer
    : [...(activeDetail?.versions ?? [])]
        .filter((v) => hasFile(v))
        .sort((a, b) => b.version_number - a.version_number)[0];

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
            <Select
              size="small"
              allowClear
              placeholder="Filter by party…"
              value={partyId ?? undefined}
              onChange={(v) => setPartyId(v ?? null)}
              options={parties.map((p) => ({ value: p.id, label: `${p.name} (${p.role_label})` }))}
            />
            <Checkbox checked={showHistory} onChange={(e) => setShowHistory(e.target.checked)}>
              Show earlier versions inline
            </Checkbox>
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
            placeholder="Search title, form, EV-label…"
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
              extra: currentVer?.evidence?.label ? (
                <Button
                  size="small"
                  onClick={() =>
                    navigate(readerUrl(code, currentVer.evidence!.label!, currentVer.evidence!.version, 1))
                  }
                >
                  Full reader
                </Button>
              ) : null,
              tabs: [
                {
                  key: "details",
                  label: "Details",
                  children: (
                    <div className="reg-detail-pad">
                      <strong style={{ fontSize: 14 }}>{activeDetail.display_label}</strong>
                      <div className="reg-actions-bar">
                        <Button size="small" icon={<BranchesOutlined />} onClick={() => setVersionOpen(true)}>
                          Versions & related
                        </Button>
                        {activeDetail.versions.length >= 2 && (
                          <Button size="small" icon={<DiffOutlined />} onClick={() => setCompareOpen(true)}>
                            Compare versions
                          </Button>
                        )}
                        <Button size="small" icon={<CalendarOutlined />} onClick={() => setEventOpen(true)}>
                          Record event / service
                        </Button>
                        {(activeDetail.doc_type.is_pleading || activeDetail.home_class === 1) && currentVer && (
                          <Button
                            size="small"
                            icon={<FileTextOutlined />}
                            onClick={() => setPleadingOpen(true)}
                          >
                            Paragraphs & claims
                          </Button>
                        )}
                      </div>

                      <PropertyList labelWidth={112}>
                        <Prop label="Class">
                          {activeDetail.home_class}. {activeDetail.home_class_label}
                        </Prop>
                        <Prop label="Type">
                          {activeDetail.doc_type.name}
                          {activeDetail.doc_type.form_number && (
                            <span className="mono muted"> · Form {activeDetail.doc_type.form_number}</span>
                          )}
                        </Prop>
                        {activeDetail.official_title && (
                          <Prop label="Official title">{activeDetail.official_title}</Prop>
                        )}
                        <Prop label="Party">
                          {activeDetail.party
                            ? `${activeDetail.party.name} (${activeDetail.party.role_label})`
                            : "—"}
                        </Prop>
                        <Prop label="Branch">{activeDetail.branch_label}</Prop>
                        <Prop label="Current version">
                          {currentVer ? (
                            <span>
                              v{currentVer.version_number} · {currentVer.status_label} (
                              {currentVer.meaningful_date
                                ? `${currentVer.meaningful_date} · ${currentVer.date_kind_label}`
                                : "Undated"}
                              )
                            </span>
                          ) : (
                            "—"
                          )}
                        </Prop>
                        {fileVer?.evidence?.label && (
                          <Prop label="Source file">
                            <RefLink to={evidenceUrl(code, fileVer.evidence.label)} title="Open evidence details">
                              <span className="mono">{fileVer.evidence.label}</span>
                            </RefLink>
                            {fileVer.evidence.original_name && (
                              <span className="muted"> · {fileVer.evidence.original_name}</span>
                            )}
                            {fileVer !== currentVer && (
                              <span className="muted"> (from v{fileVer.version_number}; current version is paper only)</span>
                            )}
                          </Prop>
                        )}
                        {currentVer?.source_correspondence && (
                          <Prop label="Correspondence">
                            <RefLink
                              to={correspondenceUrl(code, currentVer.source_correspondence.label)}
                              title="Open parent correspondence message"
                            >
                              <span className="mono">{currentVer.source_correspondence.label}</span>
                            </RefLink>{" "}
                            <span className="muted">{currentVer.source_correspondence.title}</span>
                          </Prop>
                        )}
                        {activeDetail.related_family && (
                          <Prop label="Related to">
                            <RefLink to={documentsUrl(code, activeDetail.related_family.id)}>
                              {activeDetail.related_family.display_label}
                            </RefLink>
                          </Prop>
                        )}
                        {activeDetail.related_children.length > 0 && (
                          <Prop label="Related documents">
                            {activeDetail.related_children.map((c, i) => (
                              <span key={c.id}>
                                {i > 0 && ", "}
                                <RefLink to={documentsUrl(code, c.id)}>{c.display_label}</RefLink>
                              </span>
                            ))}
                          </Prop>
                        )}
                        {activeDetail.notes && <Prop label="Notes">{activeDetail.notes}</Prop>}
                      </PropertyList>
                    </div>
                  ),
                },
                {
                  key: "source",
                  label: "Source",
                  children:
                    fileVer?.evidence?.label && fileVer.evidence.version ? (
                      <div
                        style={{ height: "calc(100vh - 120px)", minHeight: 360, display: "flex", flexDirection: "column" }}
                      >
                        {fileVer !== currentVer && (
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
                        No version of this document has a viewable digital file. Use <b>Versions & related</b> to
                        attach a copy.
                      </div>
                    ),
                },
                {
                  key: "history",
                  label: "History",
                  children: (
                    <>
                      <PanelSection
                        title="Versions"
                        count={activeDetail.versions.length}
                        extra={
                          activeDetail.versions.length >= 2 ? (
                            <Button size="small" icon={<DiffOutlined />} onClick={() => setCompareOpen(true)}>
                              Compare versions
                            </Button>
                          ) : undefined
                        }
                      >
                        {activeDetail.versions.map((v) => (
                          <div key={v.id} className="reg-version-card">
                            <div className="reg-version-head">
                              <strong>
                                v{v.version_number} · {v.role_label}
                                {v.is_current && " (current)"}
                              </strong>
                              <span className="num muted">
                                {v.meaningful_date ?? "Undated"} · {v.date_kind_label}
                              </span>
                            </div>
                            <div className="reg-badges">
                              <span className="reg-pill">{v.status_label}</span>
                              {v.evidence?.label && (
                                <RefLink to={readerUrl(code, v.evidence.label, v.evidence.version, 1)}>
                                  <span className="mono">{v.evidence.label}</span>
                                </RefLink>
                              )}
                              {v.source_correspondence && (
                                <RefLink to={correspondenceUrl(code, v.source_correspondence.label)}>
                                  From <span className="mono">{v.source_correspondence.label}</span>
                                </RefLink>
                              )}
                              {v.paragraph_count > 0 && <span className="reg-pill">{v.paragraph_count} ¶ mapped</span>}
                            </div>
                            {v.summary && <div className="muted">{v.summary}</div>}
                          </div>
                        ))}
                      </PanelSection>

                      <PanelSection title="Procedural events" count={activeDetail.events.length}>
                        {activeDetail.events.length === 0 ? (
                          <p className="muted" style={{ margin: 0 }}>
                            No procedural events recorded yet.
                          </p>
                        ) : (
                          activeDetail.events.map((ev) => (
                            <div key={ev.id} className="reg-event-row">
                              <div className="reg-version-head">
                                <strong>{ev.title || ev.event_kind_label}</strong>
                                <span className="num muted">{ev.event_date ?? "Undated"}</span>
                              </div>
                              <div className="reg-badges">
                                <span className="reg-pill">{ev.event_kind_label}</span>
                                {ev.actor_label && <span className="muted">by {ev.actor_label}</span>}
                                {ev.source_correspondence && (
                                  <RefLink to={correspondenceUrl(code, ev.source_correspondence.label)}>
                                    Via <span className="mono">{ev.source_correspondence.label}</span>
                                  </RefLink>
                                )}
                              </div>
                              {ev.recipients.length > 0 && (
                                <ul className="reg-recip-list">
                                  {ev.recipients.map((rec) => (
                                    <li key={rec.id}>
                                      {rec.recipient_name || "Recipient"} — {rec.method_label}
                                      {rec.served_on ? ` on ${rec.served_on}` : ""}
                                      {rec.acknowledged ? " (acknowledged)" : ""}
                                    </li>
                                  ))}
                                </ul>
                              )}
                              {ev.notes && <div className="muted">{ev.notes}</div>}
                            </div>
                          ))
                        )}
                      </PanelSection>
                    </>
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
        limits={{ left: { def: 248, min: 200, max: 360 }, right: { def: 430, min: 300, max: 720 } }}
      >
        {centrePanel}
      </Workspace>
      {rowMenu.menu}

      <AddDocumentDrawer
        code={code}
        open={addOpen}
        onClose={() => {
          setAddOpen(false);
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
            onClose={() => setVersionOpen(false)}
            onSaved={(updated) => queryClient.setQueryData(["register-detail", code, updated.id], updated)}
          />
          <RecordEventModal
            code={code}
            family={activeDetail}
            open={eventOpen}
            onClose={() => setEventOpen(false)}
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
