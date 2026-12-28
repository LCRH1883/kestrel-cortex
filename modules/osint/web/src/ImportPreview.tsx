import { apiUrl } from "@caseorg/api-client/http";
import { type Original } from "./evidenceData";
import type { ArchiveManifest, CapturePreview, CsvPreview, Dataset } from "./importData";

export function CaptureInstructions() {
  return <details className="capture-details"><summary>Capture a browser tab</summary>
    <ol className="capture-steps"><li><a href={apiUrl("browser-capture/helper.zip")} download>Download the capture helper</a> and unzip it.</li>
      <li>In Chrome or Edge, open Extensions, enable Developer mode and select <strong>Load unpacked</strong>. Choose the extracted folder.</li>
      <li>Open the source page and choose <strong>Capture this page</strong> in the helper. Select <strong>Open in OSINT</strong> to choose an investigation, or <strong>Save capture file</strong> to import here.</li>
    </ol>
  </details>;
}

export function CaptureFields({ preview, previous }: { preview: CapturePreview; previous?: Original }) {
  return <><div className="import-summary"><strong>{preview.title || "Captured page"}</strong>
    <p className="capture-address">{preview.url}</p>
    <p>{new Date(preview.captured_at).toLocaleString()} · {preview.has_screenshot ? "Viewport screenshot included" : "Screenshot unavailable"}</p>
    {preview.excerpt && <blockquote>{preview.excerpt}</blockquote>}
    {!!preview.limitations.length && <details><summary>Capture limitations</summary><ul>{preview.limitations.map((reason, i) => <li key={i}>{reason}</li>)}</ul></details>}
  </div>
    <label>Evidence title<input name="title" required maxLength={240} defaultValue={(preview.title || preview.url).slice(0, 240)} /></label>
    <label>Publisher (optional)<input name="publisher" maxLength={240} defaultValue={previous?.publisher} /></label>
  </>;
}

export function ArchiveFields({ preview, filename, previous }: { preview: ArchiveManifest; filename: string; previous?: Original }) {
  return <><section className="import-summary"><h3>Archive preview</h3>
    <p>WACZ {preview.version} · {preview.page_count} {preview.page_count === 1 ? "page" : "pages"} · {preview.response_count} archived responses</p>
    {preview.pages.length > 0 && <ul>{preview.pages.slice(0, 3).map(page =>
      <li key={page.number}>{page.title || page.url}</li>)}</ul>}
  </section>
    <label>Evidence title<input name="title" maxLength={240} required defaultValue={(previous?.title || preview.title || filename).slice(0, 240)} /></label>
    <label>Publisher (optional)<input name="publisher" maxLength={240} defaultValue={previous?.publisher} /></label>
  </>;
}

export function CsvFields({ preview, name, previous, priorDataset }: { preview: CsvPreview; name: string; previous?: Original; priorDataset?: Dataset }) {
  const initial = (role: keyof Dataset["mapping"]) => {
    const index = priorDataset?.mapping[role];
    const match = typeof index === "number" && priorDataset ? preview.columns.indexOf(priorDataset.columns[index]) : -1;
    return match >= 0 ? String(match) : "";
  };
  const choose = (role: keyof Dataset["mapping"], label: string) => <label>{label}
    <select name={`${role}_column`} required={role === "label"} defaultValue={initial(role)}>
      <option value="">{role === "label" ? "Choose column" : "None"}</option>
      {preview.columns.map((col, i) => <option key={i} value={i}>{col}</option>)}
    </select></label>;
  return <><section className="import-summary"><h3>CSV preview</h3><p>{preview.row_count.toLocaleString()} records · {preview.columns.length} columns</p>
    <div className="records-scroll" role="region" aria-label="CSV preview table" tabIndex={0}><table className="records-table">
      <thead><tr><th scope="col">Record</th>{preview.columns.map((h, i) => <th key={i} scope="col">{h}</th>)}</tr></thead>
      <tbody>{preview.rows.map(r => <tr key={r.number}><th scope="row">{r.number}</th>{r.values.map((v, i) => <td key={i}>{v}</td>)}</tr>)}</tbody>
    </table></div>
  </section>
    <label>Dataset title<input name="title" required maxLength={240} defaultValue={previous?.title || name.replace(/\.csv$/i, "").slice(0, 240)} /></label>
    <label>Dataset edition<input name="edition" required maxLength={160} placeholder="e.g. June 2026 register" /></label>
    <fieldset className="capture-details"><legend>Column mapping</legend>{choose("label", "Record label or entity")}{choose("identifier", "Identifier (optional)")}{choose("date", "Date (optional)")}</fieldset>
    <details className="capture-details"><summary>Dataset provenance</summary>
      <label>Publisher<input name="publisher" maxLength={240} defaultValue={previous?.publisher} /></label>
      <label>Source URL<input type="url" name="url" maxLength={2048} defaultValue={previous?.url} /></label>
    </details>
  </>;
}
