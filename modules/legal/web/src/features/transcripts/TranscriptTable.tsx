import { PlusOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Table } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useCallback, useEffect, useState, type KeyboardEvent } from "react";
import { FilterBar, type FacetField } from "@caseorg/ui/lists/FilterBar";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import type { Transcript } from "./api";
import {
  excerptSplit, excerptTotal, filterTranscripts, TRANSCRIPT_VIEWS, transcriptFacets, transcriptView, viewCounts, type ExcerptCounts,
} from "./transcriptList";

interface Props {
  code: string;
  rows: Transcript[];
  loading: boolean;
  error: boolean;
  /** Excerpts for court by transcript; undefined while they load or when they could not be counted. */
  excerpts?: ExcerptCounts;
  excerptsFailed: boolean;
  params: URLSearchParams;
  go: (change: Record<string, string | undefined>, replace?: boolean) => void;
  onAdd: () => void;
  selected?: number;
  onSelect: (id: number) => void;
}

/** Whether every line of the file found its page and line. */
export function LayoutState({ count }: { count: number }) {
  return count > 0
    ? <StatusChip tone="warn">{count} {count === 1 ? "line" : "lines"} to check</StatusChip>
    : <StatusChip tone="ok">Checked</StatusChip>;
}

function ExcerptCell({ id, counts, failed }: { id: number; counts?: ExcerptCounts; failed: boolean }) {
  if (!counts) {
    return failed ? <span className="muted" title="Could not count the excerpts">–</span>
      : <span className="muted" aria-label="Counting the excerpts">…</span>;
  }
  const total = excerptTotal(counts, id);
  const split = excerptSplit(counts, id);
  if (!total) return <span className="muted">None</span>;
  return <><span className="num">{total}</span>{split && <span className="tr-split num">{split}</span>}</>;
}

/**
 * The transcripts list: view tabs, one filter bar and a table. A click shows the transcript's excerpts at the right;
 * its label, a double click or Enter opens its pages.
 */
export function TranscriptTable({ code, rows, loading, error, excerpts, excerptsFailed, params, go, onAdd, selected, onSelect }: Props) {
  const view = transcriptView(params.get("view"));
  const filter = {
    view, q: params.get("q") ?? "", witness: params.get("witness") ?? "", year: params.get("year") ?? "",
    excerpts: params.get("excerpts") ?? "",
  };
  // The box keeps what is typed; the address follows after a pause (a fast typist would otherwise lose letters).
  const [q, setQ] = useState(filter.q);
  useEffect(() => setQ(filter.q), [filter.q]);
  useEffect(() => {
    if (q === filter.q) return;
    const t = setTimeout(() => go({ q: q || undefined }, true), 250);
    return () => clearTimeout(t);
  }, [q]); // eslint-disable-line react-hooks/exhaustive-deps
  const [width, setWidth] = useState(1000);
  const watch = useCallback((element: HTMLDivElement | null) => {
    if (!element) return;
    const resize = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    resize.observe(element);
    return () => resize.disconnect();
  }, []);
  const counts = viewCounts(rows);
  const inTab = filterTranscripts(rows, { view, q: "", witness: "", year: "" });
  const shown = filterTranscripts(rows, { ...filter, q }, excerpts);
  const facets = transcriptFacets(inTab, excerpts);
  const fields: FacetField[] = [
    { key: "witness", label: "Witness", multiple: false, options: facets.witness },
    { key: "year", label: "Year taken", multiple: false, options: facets.year },
    ...(excerpts ? [{ key: "excerpts", label: "Excerpts", multiple: false, options: facets.excerpts }] : []),
  ];
  const openRow = (id: number) => go({ t: String(id), check: undefined, at: undefined });
  const move = (event: KeyboardEvent) => {
    if ((event.target as HTMLElement).closest("a, button, input")) return;
    if (event.key === "Enter" && selected) return openRow(selected);
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault();
    const next = shown[shown.findIndex((t) => t.id === selected) + (event.key === "ArrowDown" ? 1 : -1)];
    if (next) onSelect(next.id);
  };

  const narrow = width < 760;
  const witness = (t: Transcript) => t.witness ? <StatusChip tone="info">{t.witness.name}</StatusChip>
    : <span className="muted">Not named</span>;
  const columns: ColumnsType<Transcript> = [
    { title: "Label", key: "label", width: 88,
      render: (_, t) => <RefLink className="id" to={`/c/${encodeURIComponent(code)}/transcripts?t=${t.id}`}
        onClick={(e) => { if (!e.metaKey && !e.ctrlKey) { e.preventDefault(); openRow(t.id); } }}>{t.label}</RefLink> },
    { title: "Title", key: "title", render: (_, t) => (
      <>
        <span className="cell-ellipsis tr-title" title={t.title}>{t.title}</span>
        <span className="tr-from">From file <RefLink className="id" to={evidenceUrl(code, t.evidence_label)}>{t.evidence_label}</RefLink>
          {narrow && t.witness && <> · {t.witness.name}</>}</span>
      </>
    ) },
    ...(narrow ? [] : [{ title: "Witness", key: "witness", width: 140, render: (_: unknown, t: Transcript) => witness(t) }]),
    { title: "Taken on", dataIndex: "taken_on", width: 104,
      render: (d: string | null) => d ? <time className="num">{formatDate(d)}</time> : <span className="muted">–</span> },
    ...(narrow ? [] : [{ title: "Pages", dataIndex: "page_count", width: 66, align: "right" as const, className: "num" },
      { title: "Excerpts", key: "excerpts", width: 112, align: "right" as const,
        render: (_: unknown, t: Transcript) => <ExcerptCell id={t.id} counts={excerpts} failed={excerptsFailed} /> }]),
    { title: narrow ? "Lines" : "Page and line check", key: "layout", width: 160, render: (_, t) => <LayoutState count={t.unexplained} /> },
  ];
  const none = !loading && !error && rows.length === 0;

  return (
    <>
      <PageTabs>
        <ViewTabs label="Transcript views" controls="transcript-list" active={view}
          tabs={TRANSCRIPT_VIEWS.map((v) => ({ key: v.key, label: v.label, title: v.title, count: loading ? undefined : counts[v.key] }))}
          onSelect={(key) => go({ view: key === "all" ? undefined : key })} />
      </PageTabs>
      <FilterBar label="Transcript filters"
        search={{ value: q, onChange: setQ, label: "Search transcripts", placeholder: "Label, title, witness or file" }}
        fields={fields}
        value={{ witness: filter.witness ? [filter.witness] : [], year: filter.year ? [filter.year] : [],
          excerpts: filter.excerpts ? [filter.excerpts] : [] }}
        onChange={(next, key) => go({ [key]: next[key]?.[0] })}
        onClearAll={() => { setQ(""); go({ q: undefined, witness: undefined, year: undefined, excerpts: undefined }); }}
        trailing={<span className="muted num" role="status">{shown.length} of {rows.length}</span>} />
      {error && <div className="tr-pad"><Alert type="error" showIcon title="Could not load the transcripts." /></div>}
      <div ref={watch} id="transcript-list" className="dense-table ev-table tr-table" tabIndex={none ? undefined : 0} role="region"
        aria-label="Transcripts. Use the up and down arrow keys to move, Enter to open." onKeyDown={move}>
        {none ? (
          <EmptyState title="No transcripts yet"
            actions={<Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={onAdd}>Add transcript</Button>}>
            Add a .txt or PDF transcript, or open a file in Evidence and choose Read as transcript.
          </EmptyState>
        ) : !error && (
          <>
            <Table<Transcript> size="small" rowKey="id" tableLayout="fixed" sticky columns={columns} dataSource={shown} loading={loading}
              pagination={false} locale={{ emptyText: "No transcripts match these filters." }}
              rowClassName={(t) => (t.id === selected ? "is-selected" : "")}
              onRow={(t) => ({ onClick: () => onSelect(t.id), onDoubleClick: () => openRow(t.id), "aria-selected": t.id === selected })} />
            <p className="tr-hint">You can also open a file in Evidence and choose <b>Read as transcript</b>. Page and line numbers come
              from the transcript itself.</p>
          </>
        )}
      </div>
    </>
  );
}
