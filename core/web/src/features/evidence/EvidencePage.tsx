import { SearchOutlined, UploadOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { App, Button, Empty, Input, Table } from "antd";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, type EvidenceRow } from "@caseorg/api-client/api";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { ListRow, PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { useEvidenceTabs } from "./EvidenceDetailDrawer";
import { evidenceRowItems } from "./evidenceMenus";
import { FlagBadges } from "./FlagBadges";
import { useImportDrawer } from "./ImportDrawer";
import { kindLabel } from "./kinds";
import { ProcessingStatus } from "./ProcessingStatus";
import "./dense.css";

type Side = "court" | "privileged" | "all";

const SIDES: { value: Side; label: string }[] = [
  { value: "court", label: "For court" },
  { value: "privileged", label: "Privileged — not for court" },
  { value: "all", label: "All evidence" },
];

const FLAG_FILTERS: { value: string; label: string }[] = [
  { value: "any", label: "Any review flag" },
  { value: "none", label: "No review flag" },
  { value: "privilege_disputed,privilege_potential", label: "Privilege to review" },
  { value: "restricted", label: "Restricted" },
  { value: "family_hold", label: "Related item tagged" },
];

const PROCESSING: { value: string; label: string; statuses: string[] }[] = [
  { value: "ready", label: "Text ready", statuses: ["ready"] },
  { value: "working", label: "Processing", statuses: ["pending", "running"] },
  { value: "needs_review", label: "Needs review", statuses: ["needs_review"] },
  { value: "failed", label: "Failed", statuses: ["failed"] },
  { value: "unsupported", label: "Not readable yet", statuses: ["unsupported"] },
];

/** The item's own tag says "privileged — not for court". Potential/disputed still need review, so they stay "for court". */
const isPrivileged = (r: EvidenceRow) => (r.flags ?? []).some((f) => f.code === "privilege_asserted");

function matchesFlag(row: EvidenceRow, filter: string) {
  if (!filter) return true;
  const codes = (row.flags ?? []).map((f) => f.code);
  if (filter === "any") return codes.length > 0;
  if (filter === "none") return codes.length === 0;
  return filter.split(",").some((c) => codes.includes(c));
}

const runStatus = (r: EvidenceRow) => r.version?.extraction?.status ?? "";
const matchesProcessing = (r: EvidenceRow, p: string) =>
  !p || (PROCESSING.find((x) => x.value === p)?.statuses.includes(runStatus(r)) ?? false);

/** Evidence: views and filters (left) · dense table (centre) · selected item's details (right). */
export function EvidencePage() {
  const { code = "", label } = useParams();
  const navigate = useNavigate();
  const openImport = useImportDrawer();
  const [filter, setFilter] = useState("");
  const [flagFilter, setFlagFilter] = useState("");
  const [kind, setKind] = useState("");
  const [processing, setProcessing] = useState("");
  const [side, setSide] = useState<Side>("court");
  const [tab, setTab] = useState("details");
  const tableRef = useRef<HTMLDivElement>(null);
  const { tabs } = useEvidenceTabs(code, label);
  const { message } = App.useApp();
  const rowMenu = useContextMenuAt();

  const evidence = useQuery({
    queryKey: ["evidence", code],
    queryFn: () => api<EvidenceRow[]>(`proceedings/${code}/evidence`),
    // Keep polling while anything is still being processed.
    refetchInterval: (q) =>
      q.state.data?.some((r) => ["pending", "running"].includes(r.version?.extraction?.status ?? "")) ? 3000 : false,
  });
  const all = evidence.data ?? [];

  // Rows in this view (side) before the facet filters, so facet counts describe the view.
  const inSide = useMemo(
    () => all.filter((r) => side === "all" || (side === "privileged") === isPrivileged(r)),
    [all, side],
  );
  const rows = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return inSide.filter(
      (r) =>
        matchesFlag(r, flagFilter) &&
        (!kind || r.kind === kind) &&
        matchesProcessing(r, processing) &&
        (!q || `${r.label} ${r.title} ${r.received_from} ${r.version?.original_name}`.toLowerCase().includes(q)),
    );
  }, [inSide, filter, flagFilter, kind, processing]);

  const privilegedCount = all.filter(isPrivileged).length;
  const sideCount: Record<Side, number> = {
    court: all.length - privilegedCount,
    privileged: privilegedCount,
    all: all.length,
  };
  const kinds = useMemo(() => {
    const m = new Map<string, number>();
    inSide.forEach((r) => r.kind && m.set(r.kind, (m.get(r.kind) ?? 0) + 1));
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [inSide]);
  const filtered = !!(flagFilter || kind || processing || filter.trim());

  const open = (l: string, replace = false) => navigate(`/c/${code}/evidence/${encodeURIComponent(l)}`, { replace });

  // Keep the selected row visible when it changes (keyboard or URL).
  useEffect(() => {
    if (!label) return;
    tableRef.current?.querySelector(`[data-row-key="${CSS.escape(label)}"]`)?.scrollIntoView({ block: "nearest" });
  }, [label, rows.length]);

  function onTableKey(e: KeyboardEvent) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const t = e.target as HTMLElement;
    if (t.closest("input, textarea, .ant-select, .ant-pagination")) return;
    e.preventDefault();
    if (!rows.length) return;
    const i = rows.findIndex((r) => r.label === label);
    const next = e.key === "ArrowDown" ? Math.min(rows.length - 1, i + 1) : Math.max(0, i < 0 ? 0 : i - 1);
    open(rows[next].label, true);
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

  const left = (
    <>
      <PanelSection title={`Views · ${code}`}>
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
            onClick={() => setSide(s.value)}
          />
        ))}
      </PanelSection>
      <PanelSection title="Review flags">
        {FLAG_FILTERS.map((f) =>
          facet(f.value, flagFilter, setFlagFilter, f.label, inSide.filter((r) => matchesFlag(r, f.value)).length),
        )}
      </PanelSection>
      <PanelSection title="Kind">
        {kinds.map(([k, n]) => facet(k, kind, setKind, kindLabel(k), n))}
      </PanelSection>
      <PanelSection title="Processing">
        {PROCESSING.map((p) => {
          const n = inSide.filter((r) => matchesProcessing(r, p.value)).length;
          return n || processing === p.value ? facet(p.value, processing, setProcessing, p.label, n) : null;
        })}
      </PanelSection>
      {filtered && (
        <div className="pad">
          <Button
            size="small"
            type="link"
            style={{ padding: 0 }}
            onClick={() => {
              setFlagFilter("");
              setKind("");
              setProcessing("");
              setFilter("");
            }}
          >
            Clear filters
          </Button>
        </div>
      )}
    </>
  );

  const viewName = SIDES.find((s) => s.value === side)!.label;

  return (
    <Workspace
      id="evidence"
      reveal={{ right: label }}
      left={{ label: "Evidence views and filters", title: "Evidence", content: left }}
      right={{
        label: label ? `${label} details` : "Details",
        ...(label
          ? { tabs, activeTab: tab, onTabChange: setTab }
          : { title: "Details", content: <div className="empty-line">Select an item to see its details.</div> }),
      }}
    >
      <Toolbar>
        <span style={{ fontWeight: 600 }}>{viewName}</span>
        <span className="muted num" style={{ fontSize: 12 }}>
          {filtered || side !== "all" ? `${rows.length} of ${all.length}` : `${all.length} item(s)`}
        </span>
        <span style={{ flex: 1 }} />
        <Input
          size="small"
          prefix={<SearchOutlined aria-hidden style={{ color: "var(--c-text-3)" }} />}
          aria-label="Filter evidence"
          placeholder="Filter by label, title or source"
          allowClear
          style={{ width: 260 }}
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
        {/* Files are imported from the header's Import menu; an empty list offers it below. */}
      </Toolbar>

      <div
        ref={tableRef}
        className="dense-table"
        tabIndex={0}
        role="region"
        aria-label={`${viewName} evidence list. Use the up and down arrow keys to move between items.`}
        onKeyDown={onTableKey}
      >
        <Table<EvidenceRow>
          rowKey="label"
          size="small"
          loading={evidence.isPending}
          dataSource={rows}
          pagination={{ pageSize: 100, hideOnSinglePage: true, size: "small" }}
          tableLayout="fixed"
          scroll={{ x: 700 }}
          sticky
          rowClassName={(r) => (r.label === label ? "is-selected" : "")}
          locale={{
            emptyText: (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description={
                  all.length
                    ? side === "privileged"
                      ? "Nothing here is tagged privileged — not for court"
                      : "No items match these filters"
                    : "No evidence in this proceeding yet"
                }
              >
                {!all.length && (
                  <Button size="small" icon={<UploadOutlined />} onClick={() => openImport()}>
                    Import files
                  </Button>
                )}
              </Empty>
            ),
          }}
          onRow={(r) => ({
            ...rowMenu.bind(() =>
              evidenceRowItems(code, r, {
                navigate,
                message,
                openTab: (t) => {
                  setTab(t);
                  open(r.label);
                },
              }),
            ),
            onClick: () => open(r.label),
            "aria-selected": r.label === label,
          })}
          columns={[
            {
              title: "Label",
              dataIndex: "label",
              width: 96,
              render: (v: string) => (
                <a
                  href={`/c/${code}/evidence/${encodeURIComponent(v)}`}
                  onClick={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    open(v);
                  }}
                  className="id"
                >
                  {v}
                </a>
              ),
            },
            {
              title: "Title",
              dataIndex: "title",
              render: (v: string, r) => (
                <span className="cell-ellipsis" title={r.version?.original_name ? `${v}\n${r.version.original_name}` : v}>
                  {v}
                </span>
              ),
            },
            { title: "Kind", dataIndex: "kind", width: 76, render: (v: string | null) => kindLabel(v) },
            {
              title: "Pages",
              width: 56,
              align: "right",
              render: (_, r) => <span className="num">{r.version?.extraction?.page_count ?? "–"}</span>,
            },
            {
              title: "Received",
              dataIndex: "received_on",
              width: 96,
              render: (v: string | null) => <span className="num">{v ?? ""}</span>,
            },
            {
              title: "Processing",
              width: 164,
              render: (_, r) =>
                r.version && (
                  <ProcessingStatus
                    run={r.version.extraction}
                    code={code}
                    label={r.label}
                    version={r.version.number}
                    compact
                  />
                ),
            },
            {
              title: "Flags",
              width: 52,
              render: (_, r) => <FlagBadges flags={r.flags} dots />,
            },
          ]}
        />
        {rowMenu.menu}
      </div>
    </Workspace>
  );
}
