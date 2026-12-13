import { Alert, Button, InputNumber, Select, Skeleton } from "antd";
import { useEffect, useId, useMemo, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { apiUrl } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatsUrl, chatUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { useChatSources } from "../api";
import { plural, utc } from "../format";
import { compareUrl, offsetText, useCompare, type CompareResult, type CompareRow, type CompareStatus } from "./compareApi";
import { CompareRows, MARK, RowDetail } from "./CompareRows";
import { RowReview } from "./RowReview";
import { PDF_MAX_ROWS, savedReportPdfUrl, savedReportUrl, useSavedComparison, type SavedRow } from "./savedApi";
import { SavedComparisons } from "./SavedComparisons";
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
  const options = ready.map((s) => ({ value: s.label, label: `${s.label} · ${s.title || s.platform_label}` }));
  const row = selected != null ? rows[selected] : undefined;

  return (
    <Workspace
      id="chat-compare"
      reveal={{ right: selected != null }}
      left={{
        label: "Chats and settings",
        title: "Compare two chats",
        content: (
          <>
            <PanelSection title="Chats">
              <div className="chat-form cmp-form">
                <label htmlFor={`${fid}-a`}>A: your export</label>
                <Select id={`${fid}-a`} value={a || undefined} options={options} onChange={(v) => set({ a: v, offset: null, saved: null })} />
                <label htmlFor={`${fid}-b`}>B: their copy</label>
                <Select id={`${fid}-b`} value={b || undefined} options={options} onChange={(v) => set({ b: v, offset: null, saved: null })} />
                {a && a === b && <p className="muted chat-small">Choose two different chats.</p>}
              </div>
            </PanelSection>
            {d && saved == null && <OffsetSection d={d} tolerance={tolerance} onChange={set} />}
            {d && saved != null && (
              <PanelSection title="Saved comparison">
                <p className="chat-small">
                  Saved {utc(stored.data?.created_at)}
                  {stored.data?.created_by ? ` by ${stored.data.created_by}` : ""}. Offset{" "}
                  <b>{offsetText(d.settings.offset_seconds)}</b>, same time within {d.settings.tolerance_seconds} s.
                  The rows are as they were found then.
                </p>
                {stored.data?.note && <p className="chat-small">{stored.data.note}</p>}
              </PanelSection>
            )}
            <SavedComparisons
              code={code}
              query={reviewed}
              open={saved}
              onOpen={(c) => set(c ? { saved: c.id, a: c.a.label, b: c.b.label } : { saved: null })}
            />
            {d && <SummarySection d={d} show={show} onShow={setShow} />}
          </>
        ),
      }}
      right={{
        label: "Selected row",
        title: "Row",
        content:
          row && d ? (
            <>
              <RowDetail code={code} d={d} row={row} />
              {saved != null ? (
                <RowReview code={code} comparison={saved} row={row as SavedRow} />
              ) : (
                <p className="muted chat-small cmp-pad">Save this comparison to confirm, reject or re-match its rows.</p>
              )}
            </>
          ) : (
            <p className="muted cmp-pad">Select a row.</p>
          ),
      }}
    >
      <Toolbar>
        <RefLink to={chatsUrl(code)}>Chats</RefLink>
        {d && (
          <>
            <span className="muted">
              {saved != null && `Saved comparison ${saved}: `}
              {d.a.label} ({plural(d.a.messages, "message")}) compared with {d.b.label} (
              {plural(d.b.messages, "message")})
            </span>
            <Button size="small" disabled={!rows.length} onClick={() => setSelected((n) => step(n, -1, rows.length))}>
              Previous
            </Button>
            <Button size="small" disabled={!rows.length} onClick={() => setSelected((n) => step(n, 1, rows.length))}>
              Next
            </Button>
            <a
              className="cmp-csv"
              href={saved != null ? savedReportUrl(code, saved) : reviewed ? apiUrl(compareUrl(code, reviewed, true)) : undefined}
              download
            >
              Discrepancy report (CSV)
            </a>
            {saved != null && differenceCount(d) > PDF_MAX_ROWS && (
              <span className="muted chat-small">Too many differences for a PDF; the CSV has them all.</span>
            )}
            {saved != null && differenceCount(d) <= PDF_MAX_ROWS && (
              <>
                <a className="cmp-csv" href={savedReportPdfUrl(code, saved)} download>
                  PDF
                </a>
                <a
                  className="cmp-csv"
                  href={savedReportPdfUrl(code, saved, false)}
                  download
                  title="The same PDF without your review notes, for sharing; the review decisions stay"
                >
                  PDF without notes
                </a>
              </>
            )}
          </>
        )}
      </Toolbar>
      {!query && saved == null && (
        <p className="muted cmp-pad">Choose your export as A and their copy as B on the left.</p>
      )}
      {result.isPending && (query || saved != null) && <Skeleton active style={{ padding: 16 }} />}
      {result.isError && <Alert type="error" showIcon title={result.error.message} style={{ margin: 16 }} />}
      {d && <CompareRows rows={rows} selected={selected} onSelect={setSelected} a={d.a.label} b={d.b.label} />}
      {d && row && (
        <p className="cmp-sr" role="status">
          Row {selected! + 1} of {rows.length}: {row.label}
        </p>
      )}
      {d && !rows.length && <p className="muted cmp-pad">No rows with this filter.</p>}
      {d && (
        <p className="muted chat-small cmp-pad">
          Open a message: <RefLink to={chatUrl(code, d.a.label, { v: d.a.version, gen: d.a.generation })}>{d.a.label}</RefLink> ·{" "}
          <RefLink to={chatUrl(code, d.b.label, { v: d.b.version, gen: d.b.generation })}>{d.b.label}</RefLink>. Comparison {d.version}.
        </p>
      )}
    </Workspace>
  );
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

function OffsetSection({ d, tolerance, onChange }: {
  d: CompareResult;
  tolerance: number;
  onChange: (p: Record<string, number | null>) => void;
}) {
  const fid = useId();
  const e = d.estimate;
  const s = d.settings;
  const [minutes, setMinutes] = useState<number | null>(Math.round(s.offset_seconds / 60));
  useEffect(() => setMinutes(Math.round(s.offset_seconds / 60)), [s.offset_seconds]);
  return (
    <PanelSection title="Clock offset">
      <div className="chat-form cmp-form">
        <p className="chat-small">
          {e.pairs === 0
            ? "No message is long and unique enough on both sides to propose an offset."
            : `Proposed: B's clock is ${offsetText(e.offset_seconds)} from A's (${e.support} of ${e.pairs} unique messages agree${e.confident ? "" : "; not a clear answer"}).`}
        </p>
        <p className="chat-small">
          Using: <b>{offsetText(s.offset_seconds)}</b> ({s.offset_from === "estimate" ? "the proposal" : "set by you"}).
        </p>
        <label htmlFor={`${fid}-off`}>Offset in minutes (B minus A)</label>
        <InputNumber id={`${fid}-off`} value={minutes} onChange={(v) => setMinutes(v)} style={{ width: "100%" }} />
        <label htmlFor={`${fid}-tol`}>Same time within (seconds)</label>
        <InputNumber
          id={`${fid}-tol`}
          min={0}
          max={86400}
          value={tolerance}
          onChange={(v) => onChange({ tolerance: v ?? 120 })}
          style={{ width: "100%" }}
        />
        <div className="cmp-buttons">
          <Button size="small" onClick={() => onChange({ offset: minutes == null ? null : minutes * 60 })}>
            Use this offset
          </Button>
          {s.offset_from === "given" && (
            <Button size="small" type="link" onClick={() => onChange({ offset: null })}>
              Back to the proposal
            </Button>
          )}
        </div>
      </div>
    </PanelSection>
  );
}

function SummarySection({ d, show, onShow }: { d: CompareResult; show: Show; onShow: (s: Show) => void }) {
  const c = d.summary.counts;
  const differences = d.rows.length - c.identical;
  const choices: { value: Show; label: string; n: number }[] = [
    { value: "differences", label: c.media_unavailable ? "Differences and unchecked files" : "All differences", n: differences },
    { value: "all", label: "Every row", n: d.rows.length },
    ...d.statuses.map((s) => ({ value: s.value as Show, label: s.label, n: c[s.value] })).filter((x) => x.n > 0),
  ];
  const gaps = d.summary.runs.filter((r) => r.status === "only_a" || r.status === "only_b");
  return (
    <PanelSection title="What was found">
      <ul className="cmp-filter" aria-label="Show">
        {choices.map((x) => (
          <li key={x.value}>
            <Button
              size="small"
              type={show === x.value ? "primary" : "text"}
              aria-pressed={show === x.value}
              onClick={() => onShow(x.value)}
            >
              {x.value in MARK ? `${MARK[x.value as CompareStatus]} ` : ""}
              {x.label} · {x.n}
            </Button>
          </li>
        ))}
      </ul>
      {gaps.length > 0 && (
        <>
          <h4 className="chat-prof-h">Missing runs</h4>
          <ul className="cmp-runs">
            {gaps.map((r, i) => (
              <li key={i}>
                {plural(r.count, "message")} only in {r.status === "only_a" ? "A" : "B"} (
                {r.from === r.to ? `message ${r.from}` : `messages ${r.from}–${r.to}`}),{" "}
                {r.middle ? "between matched messages" : "at an edge"}
              </li>
            ))}
          </ul>
        </>
      )}
    </PanelSection>
  );
}
