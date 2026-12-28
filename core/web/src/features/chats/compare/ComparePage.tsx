import { DiffOutlined, DownloadOutlined, DownOutlined, FieldTimeOutlined, HistoryOutlined, MessageOutlined, UpOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Select, Skeleton } from "antd";
import { useEffect, useId, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { apiUrl } from "@caseorg/api-client/api";
import { chatUrl } from "@caseorg/ui/links/urls";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, PanelSection } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { useChatSources } from "../api";
import { ChatViewMenu } from "../ChatViewMenu";
import { compareUrl, useCompare, type CompareResult, type CompareRow, type CompareStatus } from "./compareApi";
import { CompareRows, RowDetail } from "./CompareRows";
import { CompareSummary } from "./CompareSummary";
import { RowReview } from "./RowReview";
import { PDF_MAX_ROWS, savedReportPdfUrl, savedReportUrl, useSavedComparison, useSavedComparisons, type SavedRow } from "./savedApi";
import { SaveComparison, SavedComparisons } from "./SavedComparisons";
import { saveFile } from "../../downloads/saveFile";
import "../chats.css";
import "./compare.css";

const num = (s: string | null) => (s != null && /^-?\d+$/.test(s) ? Number(s) : undefined);
type Show = "differences" | "all" | CompareStatus;

/**
 * Two exports of one conversation side by side: yours (A) and their copy (B). Every message gets a status in words
 * (identical, text differs, only in A …). The offset and tolerance live in the URL
 * (/c/:code/chats/compare?a=&b=&offset=&tolerance=), and the report is a CSV with line numbers and hashes.
 * "Save this comparison" keeps the rows as a record; ?saved=<id> opens one, with a review of each row.
 */
export function ComparePage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const a = params.get("a") ?? "";
  const b = params.get("b") ?? "";
  const offset = num(params.get("offset"));
  const tolerance = num(params.get("tolerance")) ?? 120;
  const navigate = useNavigate();
  const sources = useChatSources(code);
  const ready = (sources.data?.sources ?? []).filter((s) => s.status === "ready" || s.status === "needs_review");
  const query = a && b && a !== b ? { a, b, offset, tolerance } : null;
  const saved = num(params.get("saved"));
  const live = useCompare(code, saved == null ? query : null);
  const stored = useSavedComparison(code, saved);
  const result = saved != null ? stored : live;
  const [show, setShow] = useState<Show>("differences");
  const [selected, setSelected] = useState<number>();
  const d: CompareResult | undefined = result.data;
  const reviewed = query && d?.snapshot ? { ...query, snapshot: d.snapshot } : null;
  const rows = useMemo(() => filterRows(d?.rows ?? [], show), [d, show]);
  useEffect(() => setSelected(undefined), [a, b, offset, tolerance, saved, show, d?.snapshot]);
  const set = (next: Record<string, string | number | null | undefined>) => {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) if (v == null || v === "") p.delete(k); else p.set(k, String(v));
    setParams(p, { replace: true });
  };
  const fid = useId();
  const options = ready.map((s) => ({ value: s.label, label: `${s.title || s.platform_label} · ${s.label}` }));
  const row = selected != null ? rows[selected] : undefined;
  const [tab, setTab] = useState("row");
  const [listing, setListing] = useState(false);
  const count = useSavedComparisons(code).data?.comparisons.length;
  const move = (by: number) => { setSelected((n) => step(n, by, rows.length)); setTab("row"); };
  const reports = saved != null ? [
    { key: "csv", label: "Discrepancy report (CSV)", onSelect: () => saveFile(savedReportUrl(code, saved)) },
    ...(d && differenceCount(d) > PDF_MAX_ROWS
      ? [{ key: "pdf", label: "PDF", disabled: true, reason: "Too many differences for a PDF; the CSV has them all" }]
      : [{ key: "pdf", label: "PDF", onSelect: () => saveFile(savedReportPdfUrl(code, saved)) },
        { key: "shared", label: "PDF without notes, for sharing", onSelect: () => saveFile(savedReportPdfUrl(code, saved, false)) }]),
  ] : [
    { key: "csv", label: "Discrepancy report (CSV)", disabled: !reviewed, onSelect: () => reviewed && saveFile(apiUrl(compareUrl(code, reviewed, true))) },
    { key: "pdf", label: "PDF", disabled: true, reason: "Save this comparison to make a PDF" },
  ];

  return (
    <Workspace
      id="chat-compare"
      reveal={{ right: selected != null }}
      right={{
        label: "Selected row and summary",
        activeTab: tab,
        onTabChange: setTab,
        extra: d && <>
          <Button size="small" type="text" icon={<UpOutlined />} aria-label="Previous" title="Previous row" disabled={!rows.length} onClick={() => move(-1)} />
          <Button size="small" type="text" icon={<DownOutlined />} aria-label="Next" title="Next row" disabled={!rows.length} onClick={() => move(1)} />
        </>,
        tabs: [
          { key: "row", label: "Row", children: row && d ? (
            <>
              <RowDetail code={code} d={d} row={row} position={`Row ${selected! + 1} of ${rows.length}`} />
              {saved != null ? <RowReview code={code} comparison={saved} row={row as SavedRow} />
                : <PanelSection title="Your review"><p className="muted">Save this comparison to confirm, reject or match rows by hand.</p></PanelSection>}
            </>
          ) : <p className="muted cmp-pad">Select a row.</p> },
          { key: "summary", label: "Summary", children: d ? <CompareSummary d={d} tolerance={tolerance} onChange={set}
            saved={saved != null ? { created_at: stored.data?.created_at, created_by: stored.data?.created_by, note: stored.data?.note } : undefined} />
            : <p className="muted cmp-pad">Choose two copies to compare.</p> },
        ],
      }}
    >
      <PageHeader title="Chats" sub={saved != null ? `Saved comparison ${saved}` : d ? "2 copies compared" : "Compare two copies"} actions={<>
        {d && <MoreMenu label="Report" className="pick--line" items={reports}><DownloadOutlined /> Report</MoreMenu>}
        {saved != null ? <Button type="primary" onClick={() => set({ saved: null })}>Back to comparing now</Button>
          : reviewed && <SaveComparison code={code} query={reviewed} onSaved={(c) => set({ saved: c.id, a: c.a.label, b: c.b.label })} />}
        <MoreMenu label="More comparison actions" items={[
          { key: "saved", label: `Saved comparisons${count ? ` (${count})` : ""}…`, icon: <HistoryOutlined />, onSelect: () => setListing(true) },
          { key: "clock", label: "Clock offset", icon: <FieldTimeOutlined />, disabled: !d, onSelect: () => setTab("summary") },
          ...(d ? [{ type: "divider" as const },
            ...[d.a, d.b].map((c, i) => ({ key: `open${i}`, label: `Open ${c.label}`, icon: <MessageOutlined />,
              onSelect: () => navigate(chatUrl(code, c.label, { v: c.version, gen: c.generation })) }))] : []),
        ]} />
      </>} />
      <PageTabs>
        <ViewTabs label="What was found" active={show} onSelect={(k) => setShow(k as Show)} tabs={d ? tabsOf(d) : [{ key: "differences", label: "All differences", count: null }]}
          trailing={<ChatViewMenu code={code} view="compare" label={a || undefined} sideBySide={[a, b].filter(Boolean)} />} />
      </PageTabs>
      <div className="cmp-pick">
        <label htmlFor={`${fid}-a`}>A: yours</label>
        <Select id={`${fid}-a`} placeholder="Your export" value={a || undefined} options={options} onChange={(v) => set({ a: v, offset: null, saved: null })} />
        <label htmlFor={`${fid}-b`}>B: theirs</label>
        <Select id={`${fid}-b`} placeholder="Their copy" value={b || undefined} options={options} onChange={(v) => set({ b: v, offset: null, saved: null })} />
      </div>
      {a && a === b && <Alert banner type="warning" title="Choose two different chats." />}
      {!query && saved == null && (a !== b || !a) && (
        <EmptyState icon={<DiffOutlined />} title="Choose your export as A and their copy as B." />
      )}
      {result.isPending && (query || saved != null) && <Skeleton active style={{ padding: 16 }} />}
      {result.isError && <Alert type="error" showIcon title={result.error.message} style={{ margin: 16 }} />}
      {d && <CompareRows rows={rows} selected={selected} onSelect={(n) => { setSelected(n); setTab("row"); }} a={d.a.label} b={d.b.label} />}
      {d && row && (
        <p className="sr-only" role="status">
          Row {selected! + 1} of {rows.length}: {row.label}
        </p>
      )}
      {d && !rows.length && <p className="muted cmp-pad">No rows with this filter.</p>}
      {listing && <SavedComparisons code={code} open={saved} onClose={() => setListing(false)}
        onOpen={(c) => { setListing(false); set({ saved: c.id, a: c.a.label, b: c.b.label }); }} />}
    </Workspace>
  );
}

/** The differences together, every kind that was found, and every row. */
function tabsOf(d: CompareResult) {
  const c = d.summary.counts;
  return [
    { key: "differences", label: c.media_unavailable ? "Differences and unchecked files" : "All differences", count: d.rows.length - c.identical },
    ...d.statuses.filter((s) => c[s.value] > 0 && s.value !== "identical").map((s) => ({ key: s.value as string, label: s.label, count: c[s.value] })),
    { key: "all", label: "Every row", count: d.rows.length },
    ...d.statuses.filter((s) => c[s.value] > 0 && s.value === "identical").map((s) => ({ key: s.value as string, label: s.label, count: c[s.value] })),
  ];
}

/** Rows that are not identical, from the summary (a saved comparison's rows may arrive in pages). */
const differenceCount = (d: CompareResult) =>
  Object.entries(d.summary.counts).reduce((n, [k, v]) => (k === "identical" ? n : n + v), 0);

function step(n: number | undefined, by: number, len: number) {
  if (n == null) return by > 0 ? 0 : len - 1;
  return Math.min(len - 1, Math.max(0, n + by));
}

function filterRows(rows: CompareRow[], show: Show) {
  if (show === "all") return rows;
  if (show === "differences") return rows.filter((r) => r.status !== "identical");
  return rows.filter((r) => r.status === show);
}
