import { DraftShelf } from "./DraftShelf";
import { useState, type FormEvent } from "react";
import { skipToken, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ArchiveReportSharing } from "./ArchiveReportSharing";
import { Empty, Failure } from "./controls";
import { displayDate, submit, type Investigation } from "./data";
import { originalUrl } from "./evidenceData";
import { SavedRegion } from "./RegionReader";
import { analysisUrl, citationLabel, reportsKey, reportUrl, type Finding, type Preview, type ReportFigure, type ReportRevision } from "./reportData";
import { emptyDraft, MAX_REPORT_FINDINGS, reportDraftKey, type ReportDraft } from "./reportDraft";
import { reliabilityLabels } from "./sourceReviewData";

function FindingDetail({ id, finding }: { id: number; finding: Finding }) {
  const text = finding.body.replace(/\s+/g, " ").trim();
  return <details className="report-choice-detail">
    <summary id={`finding-detail-${finding.id}`}>{text.length > 110 ? text.slice(0, 105) + "…" : text}</summary>
    <p className="preserve">{finding.body}</p>
    <ul>{finding.citations.filter(c => c.capture_side).map(c => <li key={c.anchor_id}>
      {citationLabel(c)} · <RefLink newTab to={originalUrl(id, c.original_id, c.anchor_id)}>{c.filename} · {c.locator}</RefLink>
    </li>)}</ul>
  </details>;
}

function Illustration({ chart }: { chart: ReportFigure }) {
  return <section className="text-section">
    <h3>{chart.heading}</h3><p>{chart.caption}</p>
    {chart.nodes.length > 0 && <svg viewBox="0 0 170 84" role="img" aria-label={chart.heading}
      style={{ display: "block", background: "var(--c-ground)", width: "100%", maxWidth: 620 }}>
      {!chart.edges.length && <g stroke="var(--c-line-pane)" strokeWidth={0.3}>
        {Array.from({ length: 7 }, (_, i) => <line key={i} x1={(i + 1) * 21.25} x2={(i + 1) * 21.25} y1={0} y2={84} />)}
        {[21, 42, 63].map(y => <line key={y} x1={0} x2={170} y1={y} y2={y} />)}
      </g>}
      {chart.edges.map(([a, b], i) => <line key={i} x1={chart.nodes[a - 1][0]} x2={chart.nodes[b - 1][0]}
        y1={chart.nodes[a - 1][1]} y2={chart.nodes[b - 1][1]} stroke="var(--c-text-2)" strokeWidth={0.5} />)}
      {chart.nodes.map(([x, y], i) => <g key={i}>
        <circle cx={x} cy={y} r={4} fill="var(--c-text)" />
        <text x={x} y={y + 1.4} textAnchor="middle" fill="var(--c-paper)" fontSize={4.5}>{i + 1}</text>
      </g>)}
    </svg>}
    <ul>{chart.rows.map((row, index) => <li key={index}>{row.text} {row.refs.map(n =>
      <a key={n} href={"#preview-source-" + n}>[{n}] </a>)}</li>)}</ul>
  </section>;
}

function RecipientPreview({ id, preview, selected }: { id: number; preview: Preview; selected?: Set<number> }) {
  const related = selected?.size ? preview.findings.filter(f => f.citations.some(c => selected.has(c.number))) : [];
  return <article className="recipient-preview"><h2>{preview.title}</h2>
    {preview.summary && <><h3>Executive summary</h3><p className="preserve">{preview.summary}</p></>}
    {related.length > 0 && <nav className="report-uses" aria-label="Findings citing this evidence">
      <h3>Findings citing this evidence</h3>
      <ul>{related.map(f => <li key={f.id}><a href={`#saved-finding-${f.id}`}>{f.title}</a>
        {f.citations.filter(c => selected?.has(c.number)).map(c =>
          <span key={c.number}> · {citationLabel(c)} [{c.number}]</span>)}
      </li>)}</ul>
    </nav>}
    {preview.findings.map((f) => <section key={f.id} id={`saved-finding-${f.id}`} className="text-section">
      <h3>{f.title}</h3><p className="preserve">{f.body}</p>
      <p>Confidence · {f.confidence}</p>
      {f.review_date && <p>Review date · <time dateTime={f.review_date}>{f.review_date}</time></p>}
      {f.rationale && <p className="preserve">{f.rationale}</p>}
      <ul className="brief-citations">{f.citations.map((c) => <li key={`${c.number}-${c.role}`}>
        <a href={`#preview-source-${c.number}`} className={selected?.has(c.number) ? "source-match" : undefined}>
          {citationLabel(c)} [{c.number}]</a>
      </li>)}</ul>
    </section>)}
    {preview.figures?.map(chart => <Illustration key={chart.heading} chart={chart} />)}
    {preview.figures?.length === 0 && <p role="status">No diagrams qualify for these citations. Only findings and sources will follow the summary.</p>}
    <h3>Source appendix</h3>
    {!!preview.repeats?.length && <aside className="repeat-notice" aria-label="Repeated evidence">
      <h3>Repeated evidence</h3><p>These citations may rely on the same underlying evidence.</p>
      <ul>{preview.repeats.map((group) => <li key={`${group.reason}-${group.source_numbers.join("-")}`}>
        <strong>{group.label}</strong><span className="repeat-links">{group.source_numbers.map((n) =>
          <a key={n} href={`#preview-source-${n}`}>[{n}]</a>)}</span>
      </li>)}</ul>
    </aside>}
    <ol className="appendix">{preview.sources.map((s) => <li id={`preview-source-${s.number}`} key={s.number} value={s.number}
      className={selected?.has(s.number) ? "source-match" : undefined}>
      <strong>{s.filename}</strong><p>Original {s.original_id} · Version {s.version} · {s.locator}</p>
      {s.reliability && <p>Source reliability · {reliabilityLabels[s.reliability]}</p>}
      {s.publisher && <p>Publisher · {s.publisher}</p>}
      {s.published_at && <p>Published {s.published_at}</p>}
      <p>Captured {s.captured_at}</p>
      {s.excerpt && <blockquote>{s.excerpt}</blockquote>}
      {s.region && <SavedRegion id={id} original={s.original_id} anchor={s.anchor_id} region={s.region} report />}
      {s.source_url && <p>{s.source_url}</p>}<p className="sha-value">SHA-256 <code>{s.sha256}</code></p>
      <RefLink to={originalUrl(id, s.original_id, s.anchor_id)}>Open source citation</RefLink>
    </li>)}</ol>
  </article>;
}

export function FrozenReport({ id, revision, sources }: { id: number; revision: number; sources: string | null }) {
  const saved = useQuery({
    queryKey: [...reportsKey(id), revision],
    queryFn: ({ signal }) => api<ReportRevision & { preview: Preview }>(`investigations/${id}/reports/${revision}`, { signal }),
    gcTime: 0,
  });
  return <section>
    <p><RefLink to={analysisUrl(id, "reports")}>All reports</RefLink></p>
    {saved.isPending && <p role="status">Checking saved sources…</p>}
    {saved.isError && <Failure error={saved.error} retry={() => void saved.refetch()} />}
    {saved.isSuccess && <>
      <div className="section-heading"><span>Saved report {revision} · {displayDate(saved.data.created_at)}</span>
        <a className="button-link" download href={saved.data.download_url}>Download PDF</a></div>
      <RecipientPreview id={id} preview={saved.data.preview} selected={new Set(sources?.split(",").map(Number))} />
    </>}
  </section>;
}

export function ReportsPage({ investigation, findings }: { investigation: Investigation; findings: Finding[] }) {
  const id = investigation.id;
  const client = useQueryClient();
  const path = `investigations/${id}/reports`;
  const draftKey = reportDraftKey(client, id);
  const { data: working = emptyDraft } = useQuery<ReportDraft>({ queryKey: draftKey, queryFn: skipToken, gcTime: Infinity });
  const title = working.title ?? `${investigation.title} — investigation brief`.slice(0, 200);
  const ids = working.findings.filter(selected => findings.some(f => f.id === selected));
  const selectedCitations = findings.filter(f => ids.includes(f.id)).flatMap(f => f.citations);
  const sources = [...new Map(selectedCitations.map(c => [c.anchor_id, c])).values()];
  const titleCounts = new Map<string, number>();
  for (const f of findings) titleCounts.set(f.title, (titleCounts.get(f.title) ?? 0) + 1);
  const [preview, setPreview] = useState<Preview>();
  const history = useQuery({
    queryKey: reportsKey(id),
    queryFn: async ({ signal }) => (await api<{ reports: ReportRevision[] }>(path, { signal })).reports,
  });
  const template = working.template ?? "standard";
  const draft = { title: title.trim(), finding_ids: ids, template, summary: working.summary ?? "" };
  const inspect = useMutation({ mutationFn: () => submit<Preview>(`${path}/preview`, "POST", draft), onSuccess: setPreview });
  const create = useMutation({
    mutationFn: (token: string) => submit<ReportRevision>(path, "POST", { ...draft, preview_token: token }),
    onSuccess: (saved) => {
      client.setQueryData<ReportRevision[]>(reportsKey(id), (old = []) => [saved, ...old.filter((r) => r.id !== saved.id)]);
      void history.refetch();
      setPreview(undefined);
    },
    onError: () => setPreview(undefined),
  });
  const busy = inspect.isPending || create.isPending;
  function change() { setPreview(undefined); inspect.reset(); create.reset(); }
  function updateDraft(values: Partial<ReportDraft>) {
    change();
    client.setQueryData<ReportDraft>(draftKey, (previous = emptyDraft) => ({ ...previous, ...values, dirty: true }));
  }
  function review(event: FormEvent) { event.preventDefault(); change(); inspect.mutate(); }
  if (ids.length !== working.findings.length) {
    return <section className="text-section">
      <p role="status">A finding in this draft is unavailable. Restore access or choose another draft.</p>
      <button onClick={() => { change(); client.setQueryData(draftKey, emptyDraft); }}>Close draft</button>
    </section>;
  }
  return <>
    <DraftShelf key={id} id={id} working={working} title={title} change={change} busy={busy} />
    <form onSubmit={review} className="report-builder">
      <fieldset className="plain-fields" disabled={busy}>
        <label>Report title<input required maxLength={200} value={title} onChange={(e) => updateDraft({ title: e.target.value })} /></label>
        <label>Template<select value={template} onChange={event => updateDraft({ template: event.target.value as ReportDraft["template"] })}>
          <option value="standard">Standard brief</option>
          <option value="chronology">Brief with timeline</option>
          <option value="illustrated">Illustrated report with timeline, map and graph</option>
        </select></label>
        <label>Executive summary (optional)<textarea rows={4} maxLength={4000} value={draft.summary}
          onChange={event => updateDraft({ summary: event.target.value })} /></label>
        {template !== "standard" && <p className="field-hint">
          Includes up to 30 dated events{template === "illustrated" && ", 12 mapped places and 12 relationships"}.
          All supporting citations must be in the selected findings. Review these details before sharing.
        </p>}
        <fieldset className="citation-fields"><legend>Findings to include</legend>
          {ids.length >= MAX_REPORT_FINDINGS && <p role="status">This report has reached its limit of {MAX_REPORT_FINDINGS} findings. Deselect a finding to make room.</p>}
          {findings.map((f) => {
            const showDetail = (titleCounts.get(f.title) ?? 0) > 1 && f.citations.some(c => c.capture_side);
            return <div key={f.id}><label className="check-line"><input type="checkbox" checked={ids.includes(f.id)}
              disabled={ids.length >= MAX_REPORT_FINDINGS && !ids.includes(f.id)}
              aria-describedby={showDetail ? `finding-detail-${f.id}` : undefined}
              onChange={(e) => updateDraft({ findings: e.target.checked ? [...working.findings, f.id] : working.findings.filter(v => v !== f.id) })} />{f.title}</label>
              {showDetail && <FindingDetail id={id} finding={f} />}
            </div>;
          })}
          {!findings.length && <p><RefLink to={analysisUrl(id, "findings") + "&new=1"}>Add a cited finding</RefLink> to start a report.</p>}
        </fieldset>
        {ids.length > 1 && <fieldset className="citation-fields"><legend>Report order</legend>
          <ol>{ids.map((value, i) => <li key={value}>{findings.find(f => f.id === value)?.title}{" "}
            <button type="button" disabled={i === 0} onClick={() => {
              const order = ids.slice();
              [order[i - 1], order[i]] = [value, order[i - 1]];
              updateDraft({ findings: order });
            }}>Move up</button>
          </li>)}</ol>
        </fieldset>}
        {sources.length > 0 && <ArchiveReportSharing id={id} citations={sources} />}
        <div className="compact-actions">
          <button className="secondary" disabled={!ids.length || !title.trim()}>{inspect.isPending ? "Preparing preview…" : "Preview report"}</button>
          {working.comparison && <RefLink to={working.comparison}>
            {working.comparison.includes("view=compare-files") ? "Add more file changes" : "Add more archive changes"}
          </RefLink>}
        </div>
      </fieldset>
      {inspect.isError && <><Failure error={inspect.error} />
        <p>Check report access on the cited originals.</p>
        <ul>{sources.map((c) =>
          <li key={c.anchor_id}><RefLink to={originalUrl(id, c.original_id, c.anchor_id)}>{c.filename} · {c.locator}</RefLink></li>)}</ul>
      </>}
    </form>
    {preview && <section><h2 className="section-title">Recipient preview</h2><RecipientPreview id={id} preview={preview} />
      <button className="primary" disabled={busy} onClick={() => create.mutate(preview.preview_token)}>{create.isPending ? "Creating report…" : "Create PDF report"}</button>
    </section>}
    {create.isError && <Failure error={create.error} />}
    {create.isSuccess && <div className="compact-actions">
      <p role="status" className="saved-feedback">Report created. <a download href={create.data.download_url}>Download PDF</a></p>
      <button type="button" className="secondary" onClick={() => { change(); client.setQueryData(draftKey, emptyDraft); }}>Start a new report</button>
    </div>}
    <section className="text-section"><h2>Saved reports</h2>
      {history.isPending && <p role="status">Loading reports…</p>}
      {history.isError && <Failure error={history.error} retry={() => void history.refetch()} />}
      {history.isSuccess && (history.data.length ? <ul className="history-list">{history.data.map((r) => <li key={r.id}>
        <div><RefLink to={reportUrl(id, r.id)}>{r.title}</RefLink><div className="row-meta">Report {r.id} · {displayDate(r.created_at)}</div></div>
        <a download className="button-link" href={r.download_url} aria-label={`Download report ${r.id} as PDF`}>Download PDF</a>
      </li>)}</ul> : <Empty title="No saved reports yet" />)}
    </section>
  </>;
}
