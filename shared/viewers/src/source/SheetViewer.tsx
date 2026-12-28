import { Button } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import type { Anchor, EvidenceUse } from "../pdf/types";
import { BlockTextPane, type PaneSelection } from "./BlockTextPane";
import { CsvSettings } from "./CsvSettings";
import { WorkbookSettings } from "./WorkbookSettings";
import { PassageBar } from "./PassageBar";
import { useReadOnly } from "./readOnly";
import type { ReaderModel } from "./types";

interface Props {
  code: string;
  model: ReaderModel;
  focus?: Anchor;
  rowId?: number;
  cell?: string;
  uses?: EvidenceUse[];
  defaultClaim?: string;
}

const PAGE = 150;

export function SheetViewer({ code, model, focus, rowId, cell, uses, defaultClaim }: Props) {
  const [selection, setSelection] = useState<PaneSelection | null>(null);
  const [error, setError] = useState<string>();
  const [offset, setOffset] = useState(0);
  const details = model.run?.details;
  const readOnly = useReadOnly() || model.historical;
  const busy = model.latest_run?.status === "pending" || model.latest_run?.status === "running";
  const citable = !readOnly && !busy && model.citable && !!model.run;
  // Grid and text selections both address offsets in this specific reading.
  const pending = selection && {
    ...selection.pending,
    body: { ...selection.pending.body, run_id: model.run?.id },
  };
  const count = model.blocks.length;
  const [grid, setGrid] = useState(true);
  const pane = useRef<HTMLDivElement>(null);
  const rows = useMemo(() => model.blocks.slice(offset, offset + PAGE), [model.blocks, offset]);
  const width = Math.max(0, ...rows.map((r) => r.cells?.length ?? 0));
  const target = focus?.segments[0]?.block_id ?? rowId;
  useEffect(() => {
    const index = model.blocks.findIndex((b) => b.id === target);
    if (index >= 0) setOffset(Math.floor(index / PAGE) * PAGE);
  }, [target, focus?.id, cell, model.blocks]);
  useEffect(() => {
    setSelection(null);
    setError(undefined);
    const container = pane.current;
    if (!grid || !target || !container) return;
    const row = container.querySelector(`[data-block-id="${target}"]`);
    if (!row) return;
    const mark = row.querySelector("mark");
    (mark ?? row).scrollIntoView({ block: "center", inline: "nearest" });
    if (!mark) return;
    // The side panels and narrow layout can change the grid width after the link first opens.
    const observer = new ResizeObserver(() => {
      const cell = mark.getBoundingClientRect();
      const view = container.getBoundingClientRect();
      if (cell.left < view.left || cell.right > view.right) {
        mark.scrollIntoView({ block: "nearest", inline: "center" });
      }
    });
    observer.observe(container);
    return () => observer.disconnect();
  }, [grid, offset, target, focus?.id, cell, citable]);
  const hidden = Number(details?.hidden_rows || 0) + Number(details?.hidden_columns || 0) + Number(details?.hidden_sheets || 0);
  return (
    <div className="src-viewer">
      {model.historical && (
        <div className="src-note" role="note">
          <span>Read-only · This link opens an earlier reading (generation {model.run?.generation}).</span>
        </div>
      )}
      {citable && count > 0 && <PassageBar code={code} defaultClaim={defaultClaim} pending={pending}
        error={error} onClear={() => { setSelection(null); setError(undefined); window.getSelection()?.removeAllRanges(); }}
        hint="Choose a cell to cite it. Use Reading text to select a passage." />}
      <div className="src-note" style={{ flexWrap: "wrap" }}>
        <span>{count ? `${offset + 1}–${Math.min(offset + PAGE, count)} of ${count} rows`
            : busy ? "Reading spreadsheet…" : "No visible rows available"}
          {hidden > 0 && (details?.included_hidden?.length ? " · Includes hidden cells" : " · Hidden content omitted")}
          {Number(details?.covered_cells) > 0 && " · Values underneath merged cells omitted"}
          {details?.epoch?.startsWith("1904") && " · 1904 date system"}
          {Number(details?.formulas) > 0 && " · Formulas shown without recalculation"}
          {details?.encoding && " · " + details.encoding + " · delimiter " + JSON.stringify(details.delimiter)}
          {details?.csv_options?.quoting === "single" && " · Single quotes"}
          {details?.csv_options?.quoting === "none" && " · No quoting"}
        </span>
        {model.kind === "csv" && !readOnly && <CsvSettings key={model.latest_run?.id} code={code} model={model} />}
        {model.kind === "xlsx" && hidden > 0 && !readOnly &&
          <WorkbookSettings key={model.latest_run?.id} code={code} model={model} />}
        {count > 0 && <Button size="small" onClick={() => setGrid(!grid)}>{grid ? "Reading text" : "Grid"}</Button>}
        {count > PAGE && <>
          <Button size="small" disabled={!offset} onClick={() => setOffset(offset - PAGE)}>Previous</Button>
          <Button size="small" disabled={offset + PAGE >= count} onClick={() => setOffset(offset + PAGE)}>Next</Button>
        </>}
      </div>
      {count > 0 && <div key={offset} className="src-pane__body" ref={pane}>
        {grid ? <table className="src-grid" aria-label="Spreadsheet cells">
          <thead><tr><th>Sheet · row</th>{Array.from({ length: width }, (_, i) => <th key={i}>{columnName(i)}</th>)}</tr></thead>
          <tbody>{rows.map((b) => {
            const chars = Array.from(b.text);
            return <tr key={b.key} data-block-id={b.id} aria-current={target === b.id ? "true" : undefined}>
              <th scope="row">{b.heading_path.join(" · ")}
                {b.line_start != null && b.line_end != null && <small className="src-cell-note">
                  {b.line_start === b.line_end ? `Line ${b.line_start}` : `Lines ${b.line_start}–${b.line_end}`}
                </small>}
              </th>
              {b.cells?.map(([start, end], i) => {
                const value = chars.slice(start, end).join("");
                const column = columnName(i);
                const address = column + b.key.split(":r")[1];
                const note = b.cell_notes?.[column];
                const hit = !focus ? rowId === b.id && cell === address
                  : focus.alignment?.status !== "unresolved" && focus.segments.some(
                    (part) => part.block_id === b.id && part.start != null && part.end != null && part.start < end && part.end > start);
                return <td key={i}>{value && <button type="button" title={address} disabled={!citable}
                  onClick={() => setSelection({ ranges: [], pending: { key: b.key + address, preview: value,
                    body: { label: model.label, version: model.version, block: b.key, start, end, units: "codepoint" } } })}>
                  {hit ? <mark className="src-hl src-hl--focus">{value}</mark> : value}
                </button>}
                  {note?.hidden && <small className="src-cell-note">Hidden in workbook</small>}
                  {note?.merged && <small className="src-cell-note">Merged {note.merged}</small>}
                  {note?.error && <small className="src-cell-note">Cell error</small>}
                  {note?.cache_state && <small className="src-cell-note">
                    {note.cache_state === "missing" ? "No stored result" :
                      note.cache_state === "error" ? `Stored error · ${note.cached}` : `Unverified result · ${note.cached}`}
                  </small>}
                </td>;
              })}
            </tr>;
          })}</tbody>
        </table> : <BlockTextPane code={code} label={model.label} version={model.version} blocks={rows}
          uses={uses} focus={focus} currentClaim={defaultClaim} citable={citable}
          onSelect={(sel, err) => { setSelection(sel); setError(err); }} ariaLabel="Spreadsheet rows" />}
      </div>}
    </div>
  );
}

function columnName(index: number): string {
  return (index >= 26 ? columnName(Math.floor(index / 26) - 1) : "") + String.fromCharCode(65 + index % 26);
}
