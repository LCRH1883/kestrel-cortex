import { RecordLinks } from "../links/RecordLinks";
import { CloseOutlined, FilterOutlined, EllipsisOutlined, LinkOutlined, SearchOutlined, UploadOutlined } from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Drawer, Empty, Grid, Input, Table, Tabs } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import type { EvidenceRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { ListRow, PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { SelectionBar, useAlsoUseIn } from "./alsoUseIn";
import { useEvidenceTabs } from "./EvidenceDetailDrawer";
import { evidenceRowItems } from "./evidenceMenus";
import { useEvidenceAreas } from "./evidenceAreas";
import { MoveEvidenceModal } from "./MoveEvidenceModal";
import { DeleteEvidenceModal, TrashSection, useReplaceFile } from "./EvidenceTrash";
import { FlagBadges } from "./FlagBadges";
import { useImportDrawer } from "./ImportDrawer";
import { kindLabel } from "./kinds";
import { ProcessingStatus } from "./ProcessingStatus";
import { LinkEvidenceModal, relatedListUrl, useEvidenceList } from "./RelatedEvidence";
import { evidencePage, evidenceResults, evidenceSide, isPrivileged, PAGE_SIZE, PROCESSING, RELEVANCE, SORTS, withoutEvidence, type Side } from "./evidenceList";
import { relationships } from "./Relationship";
import { LinkSelectionModal } from "./SelectionReview";
import { SavedEvidenceViews } from "./SavedEvidenceViews";
import { BulkCoding, CodingBadges, relevanceLabel, SortControl, useEvidenceCoding } from "./EvidenceCoding";
import "./dense.css";

const SIDES: { value: Side; label: string }[] = [
  { value: "court", label: "Not marked privileged" },
  { value: "privileged", label: "Privileged — not for court" },
  { value: "all", label: "All evidence" },
];

/** `optional`: a flag only some products raise; its row is shown once an item carries it. */
const FLAG_FILTERS: { value: string; label: string; optional?: boolean }[] = [
  { value: "any", label: "Any review flag" },
  { value: "none", label: "No review flag" },
  { value: "privilege_disputed,privilege_potential", label: "Privilege to review" },
  { value: "restricted", label: "Restricted" },
  { value: "family_hold", label: "Related item tagged" },
  { value: "source_changed", label: "Source changed", optional: true },
];

/** Evidence: views and filters (left) · dense table (centre) · selected item's details (right). */
interface EvidenceActions {
  username?: string;
  selectionAction?: (code: string, selected: EvidenceRow[]) => ReactNode;
}

export function EvidencePage({ username, selectionAction }: EvidenceActions) {
  const { code = "", label } = useParams();
  // A case switch must discard any open menu, pending confirmation and checked rows.
  return <CaseEvidence username={username} selectionAction={selectionAction} key={JSON.stringify([username, code])} code={code} label={label} />;
}

function CaseEvidence({ code, label, username, selectionAction }: EvidenceActions & { code: string; label?: string }) {
  const navigate = useNavigate();
  const openImport = useImportDrawer();
  const [params] = useSearchParams();
  const { key } = useLocation();
  const filter = params.get("q") ?? "";
  const flagFilter = params.get("flag") ?? "";
  const kind = params.get("kind") ?? "";
  const processing = params.get("processing") ?? "";
  const linked = params.get("linked") === "1";
  const related = params.get("related");
  const tag = params.get("tag") ?? "";
  const relevance = params.get("relevance") ?? "";
  const sort = params.get("sort") ?? "";
  const tableRef = useRef<HTMLDivElement>(null);
  // The picker outlives the switch between a side panel and a full-width drawer.
  const [group, setGroup] = useState<string[]>();
  const [linking, setLinking] = useState<string>();
  const { tabs, detail } = useEvidenceTabs(code, label, onRemoved, setLinking);
  const selected = detail.isSuccess ? detail.data.label : label;
  const tab = tabs.find((t) => t.key === params.get("tab"))?.key ?? "details";
  const narrow = Grid.useBreakpoint().md === false;
  const [showFilters, setShowFilters] = useState(false);
  const [compact, setCompact] = useState(false);
  const { message } = App.useApp();
  const rowMenu = useContextMenuAt();
  const areas = useEvidenceAreas(code);
  const [moving, setMoving] = useState<{ label: string; to: "case" | "inbox" } | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [removed, setRemoved] = useState<{ code: string; label: string }>();
  const qc = useQueryClient();
  const replaceFile = useReplaceFile(code);
  const evidence = useEvidenceList(code);
  const coding = useEvidenceCoding(code);
  const all = evidence.isSuccess ? evidence.data : [];
  const also = useAlsoUseIn(code, all);
  const side = evidenceSide(params.get("view"), all.find((r) => r.label === selected));
  const watchTable = useCallback((element: HTMLDivElement | null) => {
    tableRef.current = element;
    if (!element) return;
    const resize = new ResizeObserver(([entry]) => setCompact(entry.contentRect.width < 780));
    resize.observe(element);
    return () => resize.disconnect();
  }, []);

  // View totals cover the whole case. Filter counts narrow with the results.
  const inSide = useMemo(() => {
    if (side === "all") return all;
    if (side === "privileged") return all.filter(isPrivileged);
    return all.filter((r) => !isPrivileged(r));
  }, [all, side]);
  const source = related ? all.find((r) => r.label === related) : undefined;
  const { rows, kinds, tags, linkedCount, flagCount, processingCount, relevanceCount } = useMemo(
    () => evidenceResults(inSide, {
      related, source, filter, flagFilter, kind, processing, linked, tag, relevance, sort, coding: coding.data?.items,
    }),
    [inSide, related, source, filter, flagFilter, kind, processing, linked, tag, relevance, sort, coding.data],
  );
  const privilegedCount = all.filter(isPrivileged).length;
  const sideCount: Record<Side, number> = {
    court: all.length - privilegedCount,
    privileged: privilegedCount,
    all: all.length,
  };
  const activeFilters = [
    ["kind", kind && kindLabel(kind)],
    ["flag", flagFilter && (FLAG_FILTERS.find((f) => f.value === flagFilter)?.label ?? flagFilter)],
    ["processing", processing && (PROCESSING.find((p) => p.value === processing)?.label ?? processing)],
    ["linked", linked ? "Has related evidence" : ""],
    ["relevance", relevance && relevanceLabel(relevance)],
    ["tag", tag && `Tag: ${tag}`],
  ].filter(([, title]) => title);
  const filtered = !!(flagFilter || kind || processing || linked || related || tag || relevance || filter.trim());
  const current = evidencePage(rows, selected, params.get("page"));
  const base = `/c/${code}/evidence`;
  function url(item?: string, patch: Record<string, string> = {}, start = params) {
    const next = new URLSearchParams(start);
    for (const [key, value] of Object.entries(patch)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    return (item ? evidenceUrl(code, item) : base) + (next.size ? `?${next}` : "");
  }
  const outsideFilters = filtered && selected && inSide.some((r) => r.label === selected) &&
    !rows.some((r) => r.label === selected);
  function applyFilters(patch: Record<string, string>, replace = false) {
    setShowFilters(false);
    // BrowserRouter writes history before the next render. A quick search after a
    // filter click must build on that URL, not the previous render's search params.
    const latest = new URLSearchParams(window.location.search);
    const switchingView = "view" in patch;
    const item = switchingView || window.location.pathname === base ? undefined : label;
    navigate(url(item, {
      view: latest.get("view") || side, page: "", ...patch, ...(switchingView ? { tab: "" } : {}),
    }, latest), { replace });
  }
  const clearFilters = (reveal = false) => applyFilters({
    q: "", kind: "", processing: "", flag: "", linked: "", tag: "", relevance: "", ...(reveal ? { related: "" } : {}),
  });
  const setFacet = (key: string) => (value: string) => applyFilters({ [key]: value }, key === "q");
  const itemUrl = (l: string, t = tab) => url(l, { page: "", tab: t === "details" ? "" : t });
  const detailsUrl = (id: string) => itemUrl(id, "details");
  const open = (l: string, replace = false) => navigate(itemUrl(l), { replace });
  const changeTab = (t: string) => label && navigate(itemUrl(label, t));
  const closeDetail = () => navigate(url(undefined, { tab: "", view: side, page: current > 1 ? String(current) : "" }), { replace: true });
  function onRemoved(item: string) {
    void qc.cancelQueries({ queryKey: ["evidence", code], exact: true });
    qc.setQueryData<EvidenceRow[]>(["evidence", code], (list) => list && withoutEvidence(list, item));
    also.setPicked((picked) => picked.filter((v) => v !== item));
    setRemoved({ code, label: item });
    if (item === related) {
      // Removing the file that defines the group also ends that filter.
      navigate(url(item === selected ? undefined : label, {
        related: "", page: "", tab: item === selected ? "" : tab,
      }), { replace: true });
    } else if (item === selected) closeDetail();
  }

  // Wait for the old panel to unmount. Otherwise it immediately requests the removed item again.
  useEffect(() => {
    if (!removed || (code === removed.code && selected === removed.label)) return;
    qc.removeQueries({ queryKey: ["evidence", removed.code, removed.label] });
    qc.removeQueries({ queryKey: ["uses", removed.code, removed.label] });
    qc.removeQueries({ queryKey: ["evidence-linked-cases", removed.code, removed.label] });
    void qc.invalidateQueries({ queryKey: ["evidence"] });
    setRemoved(undefined);
  }, [code, selected, removed, qc]);

  // Keep the selected row visible when it changes (keyboard or URL).
  useEffect(() => {
    if (!selected) {
      tableRef.current?.scrollTo(0, 0);
      return;
    }
    tableRef.current?.querySelector(`[data-row-key="${CSS.escape(selected)}"]`)?.scrollIntoView({ block: "nearest" });
  }, [selected, current, rows.length]);

  function onTableKey(e: KeyboardEvent) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const t = e.target as HTMLElement;
    if (t.closest("input, textarea, .ant-select, .ant-pagination")) return;
    e.preventDefault();
    if (!rows.length) return;
    const i = rows.findIndex((r) => r.label === selected);
    const next = e.key === "ArrowDown" ? Math.min(rows.length - 1, i + 1) : Math.max(0, i < 0 ? 0 : i - 1);
    open(rows[i < 0 ? (current - 1) * PAGE_SIZE : next].label, true);
  }

  const facet = (
    value: string,
    current: string,
    set: (v: string) => void,
    title: ReactNode,
    count?: number,
    lead?: ReactNode,
  ) => (
    <ListRow
      key={value}
      selected={current === value}
      aria-pressed={current === value}
      title={
        lead ? (
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            {lead}
            {title}
          </span>
        ) : (
          title
        )
      }
      trailing={count !== undefined ? <span className="num muted">{count}</span> : undefined}
      onClick={() => set(current === value ? "" : value)}
    />
  );

  const viewName = SIDES.find((s) => s.value === side)!.label;
  const left = (
    <>
      <PanelSection title={`Case totals · ${code}`}>
        {SIDES.map((s) => (
          <ListRow
            key={s.value}
            selected={side === s.value}
            title={
              s.value === "privileged" ? (
                <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                  <span className="dot privileged" aria-hidden />
                  {s.label}
                </span>
              ) : (
                s.label
              )
            }
            trailing={<span className="num muted">{sideCount[s.value]}</span>}
            onClick={() => setFacet("view")(s.value)}
          />
        ))}
      </PanelSection>
      {username && <SavedEvidenceViews username={username} code={code} params={params} side={side}
        description={[viewName, filter.trim() && `“${filter.trim()}”`, related && `Group ${related}`,
          ...activeFilters.map(([, title]) => title),
          sort && `Order: ${SORTS.find((s) => s.value === sort)?.label ?? sort}`].filter(Boolean).join(" · ")}
        onOpen={(filters) => { setShowFilters(false); navigate(url(undefined, {}, filters)); }} />}
      <PanelSection title="Connections">
        {facet("1", linked ? "1" : "", setFacet("linked"), "Has related evidence",
          linkedCount, <LinkOutlined aria-hidden />)}
      </PanelSection>
      <PanelSection title="Review flags">
        {FLAG_FILTERS.map((f) => {
          const n = flagCount(f.value);
          if (f.optional && !n && flagFilter !== f.value) return null;
          return facet(f.value, flagFilter, setFacet("flag"), f.label, n);
        })}
      </PanelSection>
      {!!coding.data && <PanelSection title="Relevance">
        {RELEVANCE.map((r) => {
          const n = relevanceCount(r.value);
          return n || relevance === r.value ? facet(r.value, relevance, setFacet("relevance"), r.label, n) : null;
        })}
      </PanelSection>}
      {!!tags.length && <PanelSection title="Tags">
        {tags.map(([name, n]) => facet(name, tag, setFacet("tag"), name, n))}
      </PanelSection>}
      {coding.isError && <Alert type="warning" showIcon className="ev-coding-error"
        title="Tags and relevance could not be loaded."
        action={<Button size="small" onClick={() => coding.refetch()}>Retry</Button>} />}
      <PanelSection title="Kind">
        {kinds.map(([k, n]) => facet(k, kind, setFacet("kind"), kindLabel(k), n))}
      </PanelSection>
      <PanelSection title="Processing">
        {PROCESSING.map((p) => {
          const n = processingCount(p.value);
          return n || processing === p.value ? facet(p.value, processing, setFacet("processing"), p.label, n) : null;
        })}
      </PanelSection>
      <TrashSection code={code} />
    </>
  );


  const actions = (r: EvidenceRow) => evidenceRowItems(code, r, {
    navigate,
    message,
    openTab: (t) => navigate(itemUrl(r.label, t)),
    linkEvidence: () => setLinking(r.label),
    linked: also.busy ? [] : also.choices,
    // A ticked row acts for every ticked row.
    alsoUseIn: (caseCode, name) =>
      void also.run(also.picked.includes(r.label) ? also.picked : [r.label], { code: caseCode, name }),
    pickedCount: also.picked.includes(r.label) ? also.picked.length : 1,
    fileAs: areas
      .filter((x) => !x.accepts || x.accepts(r))
      .map((x) => ({ key: x.key, label: x.label, onSelect: () => x.moveTo(r) })),
    move: {
      toCase: () => setMoving({ label: r.label, to: "case" }),
      toInbox: () => setMoving({ label: r.label, to: "inbox" }),
    },
    replace: () => replaceFile.choose(r.label),
    remove: () => setDeleting(r.label),
  });
  const status = (r: EvidenceRow) => r.version && (
    <ProcessingStatus run={r.version.extraction} code={code} label={r.label} version={r.version.number} compact />
  );

  const workspace = (
    <Workspace
      id="evidence"
      limits={{ left: { def: 246 }, right: { def: 390, min: 310 } }}
      reveal={{ right: !narrow && label && key }}
      left={narrow ? undefined : { label: "Evidence views and filters", title: "Evidence", content: left }}
      right={label && !narrow ? { label: `${label} details`, tabs, activeTab: tab, onTabChange: changeTab } : undefined}
    >
      <Toolbar>
        {narrow && <Button size="small" aria-label="Evidence filters" icon={<FilterOutlined />} onClick={() => setShowFilters(true)} />}
        <span className="ev-view-name">{viewName}</span>
        <span className="muted num" style={{ fontSize: 12 }} role="status">
          {rows.length} of {all.length}
        </span>
        <Input
          size="small"
          prefix={<SearchOutlined aria-hidden style={{ color: "var(--c-text-3)" }} />}
          aria-label="Filter evidence"
          placeholder={narrow ? "Find evidence" : "Label, title, file name or source"}
          suffix={<span>{filter && <Button size="small" type="text" icon={<CloseOutlined aria-hidden />}
            aria-label={activeFilters.length || related ? "Clear search" : "Clear filters"}
            onClick={() => setFacet("q")("")} />}</span>}
          className="ev-search"
          value={filter}
          onChange={(e) => setFacet("q")(e.target.value)}
        />
        <SortControl value={sort} narrow={narrow} onChange={(value) => applyFilters({ sort: value }, true)} />
        <Button className="ev-add" size="small" icon={<UploadOutlined aria-hidden />} onClick={() => openImport(code)}>Add files</Button>
      </Toolbar>
      {related && <div className="ev-focus">
        <LinkOutlined aria-hidden />
        {source ? <>
          <span>Direct links to <RefLink className="mono" to={detailsUrl(source.label)}>{source.label}</RefLink></span>
          <span className="ev-focus-title" title={source.title}>{source.title}</span>
        </> : <span>{evidence.isPending ? "Loading group…" : "Group unavailable"}</span>}
        <Button size="small" type="text" onClick={() => setFacet("related")("")}>Exit group</Button>
      </div>}
      {!!activeFilters.length && <div className="ev-filters" role="group" aria-label="Active evidence filters">
        {activeFilters.map(([key, title]) => (
          <Button key={key} size="small" iconPlacement="end" icon={<CloseOutlined aria-hidden />}
            aria-label={`Remove ${title} filter`} onClick={() => setFacet(key)("")}>{title}</Button>
        ))}
        {(!!filter.trim() || activeFilters.length > 1) &&
          <Button type="text" size="small" onClick={() => clearFilters()}>Clear filters</Button>}
      </div>}
      <SelectionBar use={also} shown={rows} choose={setLinking} detailsUrl={detailsUrl}
        linkGroup={setGroup}>
        {!!also.picked.length && <BulkCoding code={code} labels={also.picked} disabled={also.busy}
          present={[...new Set(also.picked.flatMap((l) => coding.data?.items[l]?.tags ?? []))].sort()} />}
        {!!also.picked.length && selectionAction?.(code, also.selection.picked)}
      </SelectionBar>
      {outsideFilters && !narrow && <div className="ev-outside" role="status">
        {selected} is open outside the current filters.
        <Button size="small" type="link" onClick={() => clearFilters(true)}>Show in list</Button>
      </div>}
      {evidence.isError && <Alert type="error" showIcon title={evidence.error.message}
        action={<Button size="small" onClick={() => evidence.refetch()}>Retry</Button>} />}
      <div
        ref={watchTable}
        className="dense-table ev-table"
        tabIndex={0}
        role="region"
        aria-label={`${viewName} evidence list. Use the up and down arrow keys to move between items.`}
        onKeyDown={onTableKey}
      >
        <Table<EvidenceRow>
          rowKey="label"
          size="small"
          loading={evidence.isPending || (!!(tag || relevance) && coding.isPending)}
          dataSource={rows}
          pagination={{
            current, pageSize: PAGE_SIZE, hideOnSinglePage: true, showSizeChanger: false, size: "small",
            onChange: (n) => navigate(url(undefined, { page: String(n), view: side, tab: "" })),
          }}
          tableLayout="fixed"
          sticky
          rowClassName={(r) => (r.label === selected ? "is-selected" : "")}
          rowSelection={{
            selectedRowKeys: also.picked,
            preserveSelectedRowKeys: true,
            onChange: (keys) => also.setPicked(keys as string[]),
            columnWidth: 34,
            getTitleCheckboxProps: () => ({ "aria-label": "Select all shown", disabled: also.busy }),
            getCheckboxProps: (r) => ({
              "aria-label": `Select ${r.label}`,
              disabled: also.busy,
            }),
          }}
          locale={{
            emptyText: evidence.isPending || evidence.isError ? null : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={
                !all.length ? "No evidence yet. Add files to get started." :
                  related && !source ? "The file for this group is unavailable in this case." :
                  filtered ? "No items match these filters." : "No items in this view."
              }>
                {!!all.length && !filtered && side !== "all" &&
                  <Button size="small" onClick={() => setFacet("view")("all")}>Show all evidence</Button>}
              </Empty>
            ),
          }}
          onRow={(r) => ({
            ...rowMenu.bind(() => actions(r)),
            onClick: () => open(r.label),
            "aria-selected": r.label === selected,
          })}
          columns={[
            {
              title: "Evidence",
              render: (_, r) => (
                <div className="ev-record">
                  <div className="ev-title">
                    <RefLink className="id" to={itemUrl(r.label)}>{r.label}</RefLink>
                    <span>{r.title || r.version?.original_name}</span>
                    {!r.area && <RecordLinks code={code} source={`evidence:${r.label}`} />}
                  </div>
                  <div className="ev-meta">
                    <span>{[kindLabel(r.kind), r.version?.extraction?.page_count ? `${r.version.extraction.page_count} ${r.version.extraction.page_count === 1 ? "page" : "pages"}` : "",
                      r.received_from, r.received_on].filter(Boolean).join(" · ")}</span>
                    {source && r.label !== source.label && (
                      <span className="ev-group-relation">{relationships[r.related_types?.[source.label] ?? "related"]} {source.label}</span>
                    )}
                    {!!r.related_labels?.length && (
                      <RefLink to={related === r.label ? detailsUrl(r.label) : relatedListUrl(code, r.label)}
                        title={related === r.label ? `View links for ${r.label}` : `Show ${r.label} and its direct links in All evidence`}>
                        <LinkOutlined aria-hidden /> {r.related_labels.length} linked
                      </RefLink>
                    )}
                    <FlagBadges flags={r.flags} />
                    <CodingBadges coded={coding.data?.items[r.label]} />
                    {compact && status(r)}
                  </div>
                </div>
              ),
            },
            ...(!compact ? [{ title: "Processing", width: 192, render: (_: unknown, r: EvidenceRow) => status(r) }] : []),
            {
              title: "", width: 54,
              render: (_, r) => (
                <Button size="small" type="text" aria-label={`Actions for ${r.label}`} aria-haspopup="menu"
                  icon={<EllipsisOutlined />} onClick={(e) => {
                    e.stopPropagation();
                    rowMenu.openAtButton(e.currentTarget, actions(r));
                  }} />
              ),
            },
          ]}
        />
        {rowMenu.menu}
      </div>
      {narrow && <Drawer open={showFilters} onClose={() => setShowFilters(false)} title="Evidence filters"
        placement="left" size={300} styles={{ body: { padding: 0 } }}>{left}</Drawer>}
      {narrow && label && (
        <Drawer open autoFocus={!linking} title={label} onClose={closeDetail} size="100%" styles={{ body: { padding: 0 } }}>
          <Tabs className="ws-tabs ws-inspector" size="small" activeKey={tab} onChange={changeTab} items={tabs} />
        </Drawer>
      )}
      <DeleteEvidenceModal code={code} label={deleting} onRemoved={onRemoved} onClose={() => setDeleting(null)} />
      {replaceFile.element}
      <MoveEvidenceModal
        code={code}
        label={moving?.label ?? null}
        to={moving?.to ?? "case"}
        onRemoved={onRemoved}
        onClose={() => setMoving(null)}
      />
    </Workspace>
  );
  return (
    <>
      {workspace}
      {group && <LinkSelectionModal code={code} rows={also.selection.picked} labels={group}
        visible={new Set(rows.map((row) => row.label))} detailsUrl={detailsUrl} close={() => setGroup(undefined)}
        openItem={(id) => { setGroup(undefined); also.setPicked([]); navigate(detailsUrl(id)); }} />}
      {linking && <LinkEvidenceModal key={linking} code={code} label={linking}
        onLinked={() => also.setPicked((labels) => labels.filter((id) => id !== linking))}
        onClose={() => setLinking(undefined)} />}
    </>
  );
}
