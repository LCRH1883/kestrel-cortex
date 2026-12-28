import { passageText } from "@caseorg/viewers/pdf/cite";
import { EllipsisOutlined, FilterOutlined } from "@caseorg/ui/icons";
import { Alert, App, Button, Grid, Input, Pagination, Popover, Table } from "antd";
import { useEffect, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl, readerUrl } from "@caseorg/ui/links/urls";
import { FilterBar, type FacetField } from "@caseorg/ui/lists/FilterBar";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { EmptyState, StatusChip } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { useEvidenceCoding } from "./EvidenceCoding";
import { setImportanceItem } from "./evidenceMenus";
import {
  evidenceFlagKey, FLAG_PAGE_SIZE, flaggedEvidenceParams, IMPORTANCE, readFlagFilters, readFlagPage,
  type EvidenceFlag, type FlagFilters,
} from "./evidenceFlags";
import { FilesTop, IMPORTANT_TAB, savedKey, savedTab } from "./FilesTop";
import { fileTabPatch } from "./fileViews";
import { useEvidenceList } from "./RelatedEvidence";
import { useReviewProgress } from "./ReviewProgress";
import { useEvidenceViewsQuery } from "./SavedEvidenceViews";
import { viewParams } from "./savedViews";
import { SetImportanceDialog } from "./SetImportanceDialog";
import { useEvidenceFlagPage } from "./useEvidenceFlags";
import { useFileViews } from "./useFileViews";
import "./dense.css";
import "./evidence.css";

/** Filters with set choices, one value each, as in the address. */
const FIELDS: FacetField[] = [
  { key: "importance", label: "Importance", section: "Importance", multiple: false,
    options: Object.entries(IMPORTANCE).map(([value, label]) => ({ value, label })) },
  { key: "kind", label: "Evidence kind", section: "Evidence kind", multiple: false,
    options: [{ value: "file", label: "File" }, { value: "passage", label: "Passage" }] },
  { key: "linked", label: "Link status", section: "Links", multiple: false,
    options: [{ value: "yes", label: "Linked" }, { value: "no", label: "Unlinked" }] },
  { key: "direction", label: "Link direction", section: "Links", multiple: false,
    options: [
      { value: "supports", label: "Supports" }, { value: "contradicts", label: "Contradicts" }, { value: "context", label: "Context" },
    ] },
];

/** The two filters that are typed rather than chosen. */
function LabelFilters({ filters, onApply }: { filters: FlagFilters; onApply: (patch: Partial<FlagFilters>) => void }) {
  const [open, setOpen] = useState(false);
  const [label, setLabel] = useState("");
  const [target, setTarget] = useState("");
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onApply({ label: label.trim() || undefined, target: target.trim() || undefined });
    setOpen(false);
  }
  return (
    <Popover trigger="click" placement="bottomRight" arrow={false} open={open} destroyOnHidden
      onOpenChange={(next) => {
        if (next) { setLabel(filters.label ?? ""); setTarget(filters.target ?? ""); }
        setOpen(next);
      }}
      content={
        <form className="form-rows ev-flag-form" onSubmit={submit}
          onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setOpen(false); } }}>
          <label>File label
            <Input autoFocus size="small" value={label} placeholder="EV-0001" onChange={(e) => setLabel(e.target.value)} />
          </label>
          <label>Target ID
            <Input size="small" value={target} placeholder="Allegation or proposition ID" onChange={(e) => setTarget(e.target.value)} />
          </label>
          <div className="row-end"><Button size="small" type="primary" htmlType="submit">Apply filters</Button></div>
        </form>
      }>
      <Button size="small" type="text" icon={<FilterOutlined aria-hidden />} aria-haspopup="dialog" aria-expanded={open}>Label or target</Button>
    </Popover>
  );
}

/** The Important tab of Evidence › Files: every file and passage with an importance rating. */
export function FlaggedEvidence({ code, username }: { code: string; username?: string }) {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const filters = readFlagFilters(params);
  const page = readFlagPage(params);
  const query = useEvidenceFlagPage(code, filters, page);
  const [editing, setEditing] = useState<EvidenceFlag>();
  const rowMenu = useContextMenuAt();
  const narrow = Grid.useBreakpoint().md === false;
  const count = query.data?.count;
  const loading = query.isPending || query.isPlaceholderData;
  const lastPage = Math.max(1, Math.ceil((count ?? 0) / FLAG_PAGE_SIZE));
  const filterKey = flaggedEvidenceParams(filters).toString();
  const filtered = Object.values(filters).some(Boolean);

  // The same tabs as the file list, counted for the list they open.
  const evidence = useEvidenceList(code);
  const all = evidence.data ?? [];
  const files = useFileViews(code, "court", new URLSearchParams(), () => 0);
  const views = useEvidenceViewsQuery(username, code).data ?? [];
  const coding = useEvidenceCoding(code).data?.items;
  const reviewed = useReviewProgress(code);

  useEffect(() => {
    // Clearing the last rating on a page can reduce the number of pages.
    if (query.isPlaceholderData || count === undefined || page <= lastPage) return;
    const next = new URLSearchParams(filterKey);
    if (lastPage > 1) next.set("page", String(lastPage));
    setParams(next, { replace: true });
  }, [count, filterKey, lastPage, page, query.isPlaceholderData, setParams]);

  // Read the address again: a quick second change must build on the first, not on the last render.
  const apply = (patch: Partial<FlagFilters>, replace = false) =>
    setParams(flaggedEvidenceParams({ ...readFlagFilters(new URLSearchParams(window.location.search)), ...patch }), { replace });
  function openTab(key: string) {
    if (key === IMPORTANT_TAB) return;
    const view = views.find((v) => savedKey(v.id) === key);
    if (view?.unavailable.includes("related")) {
      message.warning(`The group item in “${view.name}” is no longer available in this case. Showing its other filters.`);
    }
    const next = view ? viewParams(view) : new URLSearchParams(Object.entries(fileTabPatch(key)).filter(([, value]) => value));
    navigate(`/c/${code}/evidence${next.size ? `?${next}` : ""}`);
  }
  const actions = (flag: EvidenceFlag) => [setImportanceItem(() => setEditing(flag), query.isSuccess)];
  const pill = (key: "label" | "target", name: string) => filters[key]
    ? [{ key, text: `${name}: ${filters[key]}`, onRemove: () => apply({ [key]: undefined }) }] : [];
  return (
    <Workspace id="flagged-evidence">
      <FilesTop code={code} total={evidence.isSuccess ? all.length : undefined} narrow={narrow} builtIn={files.tabs}
        saved={views.map((v) => ({ ...savedTab(v, all, coding, reviewed), editable: false }))} active={IMPORTANT_TAB}
        controls="important-list" onSelect={openTab} layout="table"
        onLayout={(next) => { if (next === "folders") navigate(`/c/${code}/evidence?layout=folders`); }} />
      <FilterBar label="Importance filters" fields={FIELDS}
        search={{ value: params.get("q") ?? "", label: "Search", placeholder: "Title, label, quote or note",
          onChange: (q) => {
            // Keep the words as typed (a trailing space included) while the search itself is trimmed.
            const next = flaggedEvidenceParams({ ...filters, q: undefined });
            if (q) next.set("q", q);
            setParams(next, { replace: true });
          } }}
        value={{
          importance: filters.importance ? [filters.importance] : [], kind: filters.kind ? [filters.kind] : [],
          linked: filters.linked ? [filters.linked] : [], direction: filters.direction ? [filters.direction] : [],
        }}
        onChange={(next, key) => apply({ [key]: next[key]?.[0] })}
        pills={[...pill("label", "File label"), ...pill("target", "Target ID")]}
        onClearAll={filtered ? () => setParams(flaggedEvidenceParams()) : undefined}
        trailing={<>
          <LabelFilters filters={filters} onApply={apply} />
          {count !== undefined && <span className="muted num" role="status">{count} marked {count === 1 ? "item" : "items"}</span>}
        </>} />
      {query.isError && (
        <Alert type="error" showIcon title={query.error.message}
          action={<Button size="small" onClick={() => void query.refetch()}>Retry</Button>} />
      )}
      <section id="important-list" className="dense-table ev-table ev-flag-table" aria-label="Files and passages with importance" aria-busy={query.isFetching}>
        <Table<EvidenceFlag> size="small" sticky pagination={false} loading={loading} tableLayout="fixed"
          rowKey={(flag) => evidenceFlagKey(flag.label, flag.anchor_id)}
          onRow={(flag) => rowMenu.bind(() => actions(flag))}
          dataSource={loading ? [] : query.data?.results ?? []}
          locale={{ emptyText: loading || query.isError ? null : filtered ? (
            <EmptyState title="No marked items match these filters."
              actions={<Button onClick={() => setParams(flaggedEvidenceParams())}>Clear filters</Button>} />
          ) : (
            <EmptyState title="No files or passages have an importance rating in this case.">
              Set importance from a file’s ⋯ menu, or on a passage in the reader.
            </EmptyState>
          ) }}
          columns={[
            { title: "Label", width: 92, render: (_, flag) => (
              <RefLink className="id" to={flagUrl(code, flag)} title={flag.anchor_id === null ? "Open this file" : "Open this passage in the reader"}>{flag.label}</RefLink>
            ) },
            { title: "File or passage", render: (_, flag) => <FlagSource flag={flag} /> },
            { title: "Importance", width: 128, render: (_, flag) => (
              <StatusChip tone={flag.importance === "critical" ? "warn" : flag.importance === "important" ? "info" : "neutral"}>{IMPORTANCE[flag.importance]}</StatusChip>
            ) },
            { title: "", width: 54, render: (_, flag) => (
              <Button size="small" type="text" icon={<EllipsisOutlined aria-hidden />}
                aria-label={`Actions for ${flag.anchor_id === null ? flag.label : `passage in ${flag.label}`}`}
                aria-haspopup="menu" onClick={(event) => rowMenu.openAtButton(event.currentTarget, actions(flag))} />
            ) },
          ]} />
        {rowMenu.menu}
      </section>
      {count !== undefined && count > FLAG_PAGE_SIZE && (
        <nav className="ev-flag-pager" aria-label="Importance pages">
          <Pagination size="small" current={Math.min(page, lastPage)} total={count}
            pageSize={FLAG_PAGE_SIZE} showSizeChanger={false}
            onChange={(next) => setParams(flaggedEvidenceParams(filters, next))} />
        </nav>
      )}
      {editing && <SetImportanceDialog code={code} label={editing.label} flag={editing} onClose={() => setEditing(undefined)} />}
    </Workspace>
  );
}

const flagUrl = (code: string, flag: EvidenceFlag) => (flag.anchor_id !== null || flag.version !== null
  ? readerUrl(code, flag.label, flag.version, flag.page_start, { anchor: flag.anchor_id })
  : evidenceUrl(code, flag.label));

function FlagSource({ flag }: { flag: EvidenceFlag }) {
  const location = [flag.anchor_id !== null ? "Passage" : "File", flag.version && `Version ${flag.version}`,
    flag.page_start && `Page ${flag.page_start}`].filter(Boolean).join(" · ");
  return (
    <div className="ev-record">
      {flag.title && <div className="ev-title"><span className="ev-name" title={flag.title}>{flag.title}</span></div>}
      <div className="ev-meta">{location}</div>
      {flag.quote && <q>{passageText(flag)}</q>}
      {flag.note && <div className="ev-flag-note">{flag.note}</div>}
    </div>
  );
}
