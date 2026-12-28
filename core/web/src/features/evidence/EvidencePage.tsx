import { FolderOutlined } from "@caseorg/ui/icons";
import { useQueryClient } from "@tanstack/react-query";
import { App, Button, Drawer, Grid, Table, Tabs } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { moveItems, useRowOrder } from "@caseorg/ui/lists/rowOrder";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import type { EvidenceRow } from "@caseorg/api-client/api";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { useAlsoUseIn } from "./alsoUseIn";
import { useEvidenceTabs } from "./EvidenceDetailDrawer";
import { evidenceRowItems, setImportanceItem } from "./evidenceMenus";
import { useEvidenceAreas } from "./evidenceAreas";
import { MoveEvidenceModal } from "./MoveEvidenceModal";
import { DeleteEvidenceModal, useReplaceFile } from "./EvidenceTrash";
import { useImportDrawer } from "./ImportDrawer";
import { LinkEvidenceModal, useEvidenceList } from "./RelatedEvidence";
import {
  evidencePage, evidenceResults, evidenceSide, isPrivileged, PAGE_SIZE, sideRows, SORTS, withoutEvidence, type Side,
} from "./evidenceList";
import { fileTableColumns } from "./fileCells";
import { fileFacets, filterNames, readFileFilters } from "./fileFacets";
import { FilesEmpty, LinkedGroupBar, LoadProblems } from "./FilesNotices";
import { FilesTop, IMPORTANT_TAB, savedKey, savedTab } from "./FilesTop";
import { LinkSelectionModal } from "./SelectionReview";
import { SelectionBar } from "./SelectionBar";
import { useSavedEvidenceViews } from "./SavedEvidenceViews";
import { useOwnOrder } from "./useOwnOrder";
import { SortControl, useEvidenceCoding } from "./EvidenceCoding";
import { useAiForFiles } from "./useAiForFiles";
import { FlaggedEvidence } from "./FlaggedEvidence";
import { SetImportanceDialog } from "./SetImportanceDialog";
import { flaggedEvidenceParams } from "./evidenceFlags";
import { evidenceFlagsKey, useEvidenceFlagBatch, useEvidenceFlagCount } from "./useEvidenceFlags";
import { ColumnsMenu, FolderTree, useHiddenColumns } from "./FilesColumns";
import { inFolder, stepAside, tableWidth, type FileColumn } from "./filesTable";
import { FileColumnHeader, FILE_SELECTION_WIDTH, useFileColumnLayout } from "./FileColumnLayout";
import "./dense.css";
import { reviewedColumn, useReviewProgress } from "./ReviewProgress";
import { fileTabPatch, fileView, PRIVILEGE, privilegeAfter, type FileView } from "./fileViews";
import { useFileViews } from "./useFileViews";

/** Evidence: view tabs and one filter bar over a full-width table (centre) · selected item's details (right).
 * The left panel only appears in the Folders layout, holding the folder tree. */
interface EvidenceActions {
  username?: string;
  /** Jobs for the selected (or open) items, offered in the AI view, e.g. reading statements. */
  selectionAction?: (code: string, selected: EvidenceRow[]) => ReactNode;
}

export function EvidencePage({ username, selectionAction }: EvidenceActions) {
  const { code = "", label } = useParams();
  const [params] = useSearchParams();
  if (!label && params.get("view") === "flagged") return <FlaggedEvidence key={code} code={code} username={username} />;
  // A case switch must discard any open menu, pending confirmation and checked rows.
  return <CaseEvidence username={username} selectionAction={selectionAction} key={JSON.stringify([username, code])} code={code} label={label} />;
}

function CaseEvidence({ code, label, username, selectionAction }: EvidenceActions & { code: string; label?: string }) {
  const navigate = useNavigate();
  const openImport = useImportDrawer();
  const [params] = useSearchParams();
  const { key } = useLocation();
  const filter = params.get("q") ?? "";
  const filters = readFileFilters(params);
  const { flag: flagFilter, kind, processing, linked, tag, relevance } = filters;
  const related = params.get("related");
  const sort = params.get("sort") ?? "";
  const layout = params.get("layout") === "folders" ? "folders" : "table";
  const folderParam = params.get("folder");
  const folder = folderParam === null ? null : folderParam === "(none)" ? "" : folderParam;
  const columnsShown = useHiddenColumns();
  const columnLayout = useFileColumnLayout();
  const tableRef = useRef<HTMLDivElement>(null);
  // The picker outlives the switch between a side panel and a full-width drawer.
  const [group, setGroup] = useState<string[]>();
  const [linking, setLinking] = useState<string>();
  const { tabs, detail } = useEvidenceTabs(code, label, onRemoved, setLinking, changeTab);
  const selected = detail.isSuccess ? detail.data.label : label;
  const tab = tabs.find((t) => t.key === params.get("tab"))?.key ?? "details";
  const narrow = Grid.useBreakpoint().md === false;
  const [showFolders, setShowFolders] = useState(false);
  const [tableAreaWidth, setTableAreaWidth] = useState<number>();
  const compact = tableAreaWidth !== undefined && tableAreaWidth < 780;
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
  const reviewed = useReviewProgress(code);
  const all = evidence.isSuccess ? evidence.data : [];
  const flags = useEvidenceFlagBatch(code, { kind: "file" }, all.length > 0);
  const importanceCount = useEvidenceFlagCount(code);
  const [ratingLabel, setRatingLabel] = useState<string>();
  const fileFlags = useMemo(() => new Map(flags.data?.map((flag) => [flag.label, flag])), [flags.data]);
  const also = useAlsoUseIn(code, all);
  const openAi = useAiForFiles(code, also.selection.picked, all.find((r) => r.label === selected), selectionAction);
  const side = evidenceSide(params.get("view"), all.find((r) => r.label === selected));
  const watchTable = useCallback((element: HTMLDivElement | null) => {
    tableRef.current = element;
    if (!element) return;
    const resize = new ResizeObserver(([entry]) => setTableAreaWidth(Math.floor(entry.contentRect.width)));
    resize.observe(element);
    return () => resize.disconnect();
  }, []);

  // View totals cover the whole case. Filter counts narrow with the results.
  const inSide = useMemo(() => sideRows(all, side), [all, side]);
  const source = related ? all.find((r) => r.label === related) : undefined;
  const tabView = fileView(params);
  const tabFilters = JSON.stringify(tabView);
  const results = useMemo(
    () => evidenceResults(inSide, {
      related, source, filter, flagFilter, kind, processing, linked, tag, relevance, sort, coding: coding.data?.items,
      view: JSON.parse(tabFilters) as FileView, progress: reviewed,
    }),
    [inSide, related, source, filter, flagFilter, kind, processing, linked, tag, relevance, sort, coding.data, tabFilters, reviewed],
  );
  const own = useOwnOrder(username, code, params);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const matched = useMemo(() => own.apply(results.rows), [results, own.active, own.order.join("\n")]);
  // View tabs: All files, Not reviewed, Part-read, No date yet and the newest uploads, counted by the server.
  const files = useFileViews(code, side, params, results.uploadCount);
  // Folders layout: the chosen folder of an uploaded archive narrows the table ("" = files with no folder).
  const inLayout = layout === "folders" && folder !== null;
  const rows = useMemo(
    () => (inLayout ? matched.filter((r) => inFolder(r.details?.source_folder, folder ?? "")) : matched),
    [matched, inLayout, folder],
  );
  const privilegedCount = all.filter(isPrivileged).length;
  const sideCount: Record<Side, number> = {
    court: all.length - privilegedCount,
    privileged: privilegedCount,
    all: all.length,
  };
  const activeFilters = filterNames(filters);
  const tabFiltered = tabFilters !== "{}";
  const filtered = !!(flagFilter || kind || processing || linked || related || tag || relevance || filter.trim() || inLayout ||
    tabFiltered);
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
    setShowFolders(false);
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
    q: "", kind: "", processing: "", flag: "", linked: "", tag: "", relevance: "",
    ...(reveal ? { related: "", ...fileTabPatch("files") } : {}),
  });
  const setFacet = (key: string) => (value: string) => applyFilters({ [key]: value }, key === "q");
  const itemUrl = (l: string, t = tab) => url(l, { page: "", tab: t === "details" ? "" : t });
  const detailsUrl = (id: string) => itemUrl(id, "details");
  const open = (l: string, replace = false) => navigate(itemUrl(l), { replace });
  const closeDetail = () => navigate(url(undefined, { tab: "", view: side, page: current > 1 ? String(current) : "" }), { replace: true });
  function changeTab(t: string) {
    if (label) navigate(itemUrl(label, t));
  }
  function onRemoved(item: string) {
    void qc.cancelQueries({ queryKey: ["evidence", code], exact: true });
    qc.setQueryData<EvidenceRow[]>(["evidence", code], (list) => list && withoutEvidence(list, item));
    also.setPicked((picked) => picked.filter((v) => v !== item));
    setRemoved({ code, label: item });
    void qc.invalidateQueries({ queryKey: evidenceFlagsKey(code) });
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
  }, [selected, current, rows]);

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

  const viewName = PRIVILEGE.find((s) => s.value === side)!.label;
  const saved = useSavedEvidenceViews({
    username, code, params, side, own,
    description: [files.tabName, viewName, filter.trim() && `“${filter.trim()}”`, related && `Group ${related}`,
      ...activeFilters,
      sort && `Order: ${SORTS.find((s) => s.value === sort)?.label ?? sort}`].filter(Boolean).join(" · "),
    onOpen: (filters) => navigate(url(undefined, {}, filters)),
  });
  const savedOf = (key: string) => saved.views.find((v) => savedKey(v.id) === key);
  const openView = saved.current ?? saved.changedFrom;
  const activeTab = openView ? savedKey(openView.id) : files.active;

  const facets = fileFacets({
    filters, results, side, sideCount, coded: !!coding.data, uploads: files.uploadsField,
    olderUpload: files.olderUpload ? files.view.upload : undefined,
  });
  const clearable = !!(activeFilters.length || filter.trim() || inLayout || side !== "court" || files.olderUpload);
  const folderTree = <FolderTree rows={matched} chosen={folder}
    choose={(f) => applyFilters({ folder: f === null ? "" : f || "(none)" })} />;

  const shownLabels = rows.map((r) => r.label);
  // A ticked row brings every ticked row on the list with it.
  const pickedShown = also.picked.filter((l) => shownLabels.includes(l));
  const withPicked = (l: string) => (pickedShown.includes(l) ? pickedShown : [l]);
  const rowOrder = useRowOrder<string>(own.active, (l, to) => own.move(shownLabels, withPicked(l), to));
  function changeSort(value: string) {
    if (value === "custom") own.start(shownLabels);
    else own.clear();
    applyFilters({ sort: value }, true);
  }
  const actions = (r: EvidenceRow) => [...(own.active ? [moveItems(r.label, {
    shown: shownLabels, moving: withPicked(r.label),
    others: pickedShown.includes(r.label) ? [] : pickedShown,
    onMove: (labels, to) => own.move(shownLabels, labels, to),
  })] : []), ...evidenceRowItems(code, r, {
    navigate,
    message,
    openTab: (t) => navigate(itemUrl(r.label, t)),
    linkEvidence: () => setLinking(r.label),
    setImportance: setImportanceItem(() => setRatingLabel(r.label), flags.isSuccess),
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
  })];
  const columns = fileTableColumns({
    code, itemUrl, detailsUrl, related, source, coding: coding.data?.items, flags: fileFlags, hidden: columnsShown.hidden,
    reviewed: reviewedColumn(reviewed), openMenu: (button, r) => rowMenu.openAtButton(button, actions(r)),
  });

  const selectionWidth = FILE_SELECTION_WIDTH + (own.active ? 20 : 0);
  // The table always fits: less-used columns step aside in a narrow window or beside the details, and come back.
  const aside = stepAside(columns.wide, tableAreaWidth ?? 0, selectionWidth);
  const wideColumns = columnLayout.columns(columns.wide.filter((c) => !aside.includes(c.key as FileColumn)), tableAreaWidth ?? 0);

  const filterNotice = outsideFilters && <div className="ev-outside" role="status">
    {selected} is hidden by the current filters.
    <Button size="small" type="link" onClick={() => clearFilters(true)}>Clear filters</Button>
  </div>;

  const openRow = all.find((r) => r.label === selected);
  const workspace = (
    <Workspace
      id="evidence"
      limits={{ left: { def: 246 }, right: { def: 360, min: 310 } }}
      reveal={{ right: !narrow && label && key }}
      left={!narrow && layout === "folders" ? { label: "Folders", title: "Folders", content: folderTree } : undefined}
      right={label && !narrow ? { label: `${label} details`, tabs, activeTab: tab, onTabChange: changeTab,
        popOut: { kind: "file", code, id: label }, menu: openRow && actions(openRow) } : undefined}
    >
      <FilesTop code={code} total={evidence.isSuccess ? all.length : undefined} narrow={narrow}
        builtIn={files.tabs} saved={saved.views.map((v) => savedTab(v, all, coding.data?.items, reviewed))}
        active={activeTab} controls="evidence-list" layout={layout}
        onLayout={(next) => applyFilters(next === "folders" ? { layout: "folders" } : { layout: "", folder: "" })}
        onSelect={(key) => {
          const view = savedOf(key);
          if (view) saved.open(view);
          else if (key === IMPORTANT_TAB) navigate(`${base}?${flaggedEvidenceParams()}`);
          else applyFilters(fileTabPatch(key));
        }}
        onSaveView={saved.loaded && !saved.current ? saved.save : undefined}
        onRename={(key) => { const v = savedOf(key); if (v) saved.rename(v); }}
        onDelete={(key) => { const v = savedOf(key); if (v) saved.remove(v); }}
        moreItems={(key) => saved.changedFrom && savedKey(saved.changedFrom.id) === key
          ? [{ key: "update", label: "Use the current filters", onClick: () => saved.update(saved.changedFrom!) }] : []} />
      {saved.element}
      <FilterBar label="Evidence filters"
        search={{ value: filter, onChange: setFacet("q"), label: "Filter evidence",
          placeholder: narrow ? "Find evidence" : "Label, title or file name" }}
        fields={facets.fields} value={facets.value}
        onChange={(next, key) => setFacet(key)(key === "view" ? privilegeAfter(side, next.view ?? []) : next[key]?.[0] ?? "")}
        pills={inLayout ? [{ key: "folder", text: `Folder: ${folder || "No folder"}`, onRemove: () => applyFilters({ folder: "" }) }] : []}
        onClearAll={clearable ? () => applyFilters({
          q: "", kind: "", processing: "", flag: "", linked: "", tag: "", relevance: "", folder: "", view: "court",
          ...(files.olderUpload ? { upload: "" } : {}),
        }) : undefined}
        trailing={<>
          {narrow && layout === "folders" && <Button size="small" icon={<FolderOutlined aria-hidden />} onClick={() => setShowFolders(true)}>Choose folder</Button>}
          <span className="muted num" role="status">{rows.length} of {all.length}</span>
          <SortControl value={sort} onChange={changeSort} />
          {!compact && <ColumnsMenu {...columnsShown} aside={aside} resetWidths={columnLayout.customized ? columnLayout.reset : undefined} />}
        </>} />
      {related && <LinkedGroupBar source={source} loading={evidence.isPending} detailsUrl={detailsUrl} onExit={() => setFacet("related")("")} />}
      {!narrow && filterNotice}
      <LoadProblems of={[
        { query: evidence, error: evidence.error?.message },
        { query: coding, warning: "Tags and relevance could not be loaded." },
        { query: flags, warning: "Importance could not be loaded." },
        { query: importanceCount, warning: "Importance could not be counted." },
      ]} />
      <div
        ref={watchTable}
        id="evidence-list"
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
            columnWidth: selectionWidth,
            renderCell: (_on, r, _i, box) => <>{rowOrder.grip(r.label)}{box}</>,
            getTitleCheckboxProps: () => ({ "aria-label": "Select all shown", disabled: also.busy }),
            getCheckboxProps: (r) => ({
              "aria-label": `Select ${r.label}`,
              disabled: also.busy,
            }),
          }}
          locale={{
            emptyText: evidence.isPending || evidence.isError ? null : (
              <FilesEmpty none={!all.length} filtered={filtered} missingGroup={!!related && !source} onAdd={() => openImport(code)}
                onClear={() => clearFilters(true)} onShowAll={side !== "all" ? () => setFacet("view")("all") : undefined} />
            ),
          }}
          onRow={(r) => ({
            ...rowOrder.rowProps(r.label),
            ...rowMenu.bind(() => actions(r)),
            onClick: () => open(r.label),
            "aria-selected": r.label === selected,
          })}
          columns={compact ? columns.narrow : wideColumns}
          components={compact ? undefined : { header: { cell: FileColumnHeader } }}
          scroll={compact ? undefined : { x: tableWidth(wideColumns, selectionWidth) }}
        />
        {rowMenu.menu}
      </div>
      <SelectionBar use={also} shown={rows} choose={setLinking} detailsUrl={detailsUrl} linkGroup={setGroup}
        tags={[...new Set(also.picked.flatMap((l) => coding.data?.items[l]?.tags ?? []))].sort()} askAi={openAi} />
      {narrow && layout === "folders" && <Drawer open={showFolders} onClose={() => setShowFolders(false)} title="Folders"
        placement="left" size={300} classNames={{ body: "ev-drawer" }}>{folderTree}</Drawer>}
      {narrow && label && (
        <Drawer open autoFocus={!linking} title={label} onClose={closeDetail} size="100%" classNames={{ body: "ev-drawer" }}>
          {filterNotice}
          <Tabs className="ws-tabs ws-inspector" size="small" activeKey={tab} onChange={changeTab} items={tabs} />
        </Drawer>
      )}
      <DeleteEvidenceModal code={code} label={deleting} onRemoved={onRemoved} onClose={() => setDeleting(null)} />
      {ratingLabel && <SetImportanceDialog key={ratingLabel} code={code} label={ratingLabel}
        flag={fileFlags.get(ratingLabel)} onClose={() => setRatingLabel(undefined)} />}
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
