import { countLabel } from "./countLabel";
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { apiUrl } from "@caseorg/api-client/http";
import { submit } from "./data";
import { Failure } from "./controls";
import { originalsPath } from "./evidenceData";

type Box = { x: number; y: number; width: number; height: number };
export type Marked = Record<number, { digest: string; boxes: Box[] }>;

export function RedactedPages({ id, source, marked, go, disabled }: {
  id: number; source: number; marked: Marked; go: (n: number) => void; disabled: boolean;
}) {
  const [term, setTerm] = useState("");
  const path = originalsPath(id) + "/" + source;
  const search = useMutation({ mutationFn: (value: string) =>
    submit<{ pages: number[] }>(path + "/redactions", "POST", { term: value }) });
  const pages = Object.entries(marked).map(([number, data]) => ({
    number: Number(number), digest: data.digest, boxes: data.boxes.map(b => [b.x, b.y, b.width, b.height]),
  }));
  const exportPdf = useMutation({ mutationFn: (snapshot: { marked: Marked; pages: typeof pages }) =>
    submit<{ ticket: string }>(path + "/redactions", "POST", { pages: snapshot.pages }) });
  return <details className="provenance">
    <summary>Find sensitive text and export redacted pages · {pages.length} selected</summary>
    <p>Search available embedded text and local OCR. Scans and spelling variations may be missed.
      Inspect each page and draw boxes over the sensitive areas. A search alone hides nothing.</p>
    <div className="compact-actions">
      <label>Text to find<input type="search" maxLength={160} value={term} disabled={search.isPending}
        onChange={e => { search.reset(); setTerm(e.target.value); }} /></label>
      <button disabled={!term.trim() || search.isPending} onClick={() => search.mutate(term)}>Find pages</button>
      {search.data && (search.data.pages.length ? search.data.pages.map(n =>
        <button key={n} onClick={() => go(n)}>Page {n}</button>) : <span>No matches in available text.</span>)}
    </div>
    {search.isError && <Failure error={search.error} />}
    <p>Only marked pages and pages explicitly included without masks are exported, in page order. Review the black boxes before downloading.
      Leaving the viewer discards these marks. Export up to 20 pages and 40 million pixels at once.</p>
    <div className="compact-actions">
      {pages.map(p => <button key={p.number} onClick={() => go(p.number)}>Page {p.number} · {countLabel(p.boxes.length, "mask")}</button>)}
      <button disabled={disabled || !pages.some(p => p.boxes.length) || pages.length > 20 || exportPdf.isPending}
        onClick={() => exportPdf.mutate({ marked, pages })}>Prepare redacted PDF</button>
      {!disabled && exportPdf.data && exportPdf.variables?.marked === marked &&
        <a className="button-link" download href={apiUrl(path + "/redacted.pdf?ticket=" + encodeURIComponent(exportPdf.data.ticket))}>
          Download redacted PDF · valid 5 minutes</a>}
    </div>
    {exportPdf.isError && <Failure error={exportPdf.error} />}
  </details>;
}
