import { CitationAssistant } from "./CitationAssistant";
import { PageWatches } from "./PageWatches";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { investigationUrl, submit } from "./data";
import { downloadOriginal, fileSize, isRecording, isWebArchive, loadAnchors, originalUrl, originalsKey, originalsPath, type Anchor, type Original } from "./evidenceData";
import { readerOffset, sourceSelection } from "./textSelection";
import { OriginalImport } from "./OriginalImport";
import { CapturedPage } from "./CapturedPage";
import { ArchiveReplay } from "./ArchiveReplay";
import { DatasetReader } from "./PublicRecords";
import { SourceImport } from "./SourceImport";
import { SourceReview } from "./SourceReview";
import { EvidenceBacklinks } from "./EvidenceBacklinks";
import { newWorkUrl } from "./workData";
import { comparisonUrl } from "./fileComparisonData";
import { canViewPage, RegionReader, SavedRegion } from "./RegionReader";
import { newEntityUrl, newRelationshipUrl } from "./entityData";
import { newTimelineUrl } from "./timelineData";
import { newPlaceUrl } from "./placeData";
import { EmailAttachments, isEmail } from "./EmailAttachments";
import { FileRecognition, hasScannedPages } from "./FileRecognition";
import { MoveToTrash } from "./MoveToTrash";
import { isPhoto, PhotoDetails } from "./PhotoDetails";
import { RecordingPlayer } from "./RecordingPlayer";
import { FlagButton, FlagRow, useEvidenceFlags } from "./EvidenceFlags";
import type { EvidenceFlag } from "./reviewData";

function PageReader({ id, original, anchors, selected, flags }: {
  id: number; original: Original; anchors: Anchor[]; selected?: Anchor; flags?: Map<number | null, EvidenceFlag>;
}) {
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const explicit = Number(params.get("page"));
  const archive = isWebArchive(original);
  const page = selected?.page || (archive && params.has("page") ? explicit :
    Number.isInteger(explicit) && explicit > 0 && explicit <= original.page_count ? explicit : 1);
  const hasTextPage = Number.isSafeInteger(page) && page >= 1 && page <= original.page_count;
  const [selection, setSelection] = useState<{ start: number; end: number }>();
  const input = useRef<HTMLTextAreaElement>(null);
  const base = `${originalsPath(id)}/${original.id}`;
  const reading = useQuery({
    queryKey: [...originalsKey(id), original.id, "page", page],
    queryFn: ({ signal }) => api<{ number: number; text: string; label: string }>(`${base}/pages/${page}`, { signal }),
    enabled: hasTextPage && (original.kind !== "dataset" || params.has("page") || selected?.kind === "text" || params.has("raw")),
  });
  const text = reading.data?.text;
  const label = reading.data?.label;
  useEffect(() => {
    setSelection(undefined);
    if (text === undefined || !selected || selected.kind !== "text" || selected.start === null || selected.end === null) return;
    input.current?.setSelectionRange(readerOffset(text, selected.start), readerOffset(text, selected.end));
  }, [page, text, selected]);
  const add = useMutation({
    mutationFn: (values: object) => submit<Anchor>(`${base}/anchors`, "POST", values),
    onSuccess: (anchor) => {
      client.setQueryData<Anchor[]>([...originalsKey(id), original.id, "anchors"], (old = []) =>
        [...old.filter((a) => a.id !== anchor.id), anchor]);
      void client.invalidateQueries({ queryKey: originalsKey(id), predicate: (q) => q.queryKey.includes("repeats") });
      setParams({ original: String(original.id), anchor: String(anchor.id) });
    },
  });
  const selectedSize = selection ? selection.end - selection.start : 0;
  const changePage = (value: number) => {
    setSelection(undefined);
    setParams({ original: String(original.id), page: String(value) });
  };
  return <>
    {original.kind === "dataset" && !reading.isEnabled && <div className="compact-actions">
      <RefLink to={originalUrl(id, original.id) + "&raw=1"}>Read original CSV text</RefLink>
      <button className="secondary" disabled={add.isPending} onClick={() => add.mutate({ kind: "file" })}>Cite entire file</button>
      {add.isError && <Failure error={add.error} />}
    </div>}
    {!isRecording(original) && (original.kind !== "dataset" || reading.isEnabled) && <section className="text-section"><div className="section-heading"><h2>Source text</h2>
      {original.page_count > 1 && !archive && <div className="compact-actions">
        <button type="button" className="quiet" disabled={page <= 1} onClick={() => changePage(page - 1)}>Previous page</button>
        <span>Page {page} of {original.page_count}</span>
        <button type="button" className="quiet" disabled={page >= original.page_count} onClick={() => changePage(page + 1)}>Next page</button>
      </div>}</div>
      {!hasTextPage && <p className="muted">{archive ? "No citable text was extracted for this archive page." :
        canViewPage(original) ? "No embedded text. Use the preview above for local OCR or an image citation." :
          original.reading_note ? "Download the original to inspect it, or cite the entire file." : "There is no extracted text. Download the original to inspect it, or cite the entire file."}</p>}
      {original.reading_note && <p className="muted reading-note">{original.reading_note}</p>}
      {original.text_status === "partial" && <p className="muted">Only part of this file has readable text.</p>}
      {hasTextPage && reading.isPending && <p role="status">Opening source text…</p>}
      {reading.isError && <Failure error={reading.error} retry={() => void reading.refetch()} />}
      {text !== undefined && (!archive || text.length > 0) && !reading.isError && <label className="source-reader">{label || `Page ${page}`} · Select a passage to cite
        <textarea ref={input} value={text} readOnly rows={7} key={page}
          onSelect={(e) => { const field = e.currentTarget; setSelection(sourceSelection(text, field.selectionStart, field.selectionEnd)); }} />
      </label>}
      {archive && text === "" && <p className="muted">No citable text was extracted for this archive page.</p>}
      <div className="compact-actions">
        {text !== undefined && !reading.isError && <button className="primary" disabled={!selectedSize || selectedSize > 2000 || add.isPending}
          onClick={() => add.mutate({ kind: "text", page, ...selection })}>Cite selected passage</button>}
        <button className="secondary" disabled={add.isPending} onClick={() => add.mutate({ kind: "file" })}>Cite entire file</button>
        {selectedSize > 2000 && <span role="status">Select up to 2,000 characters.</span>}
      </div>
      {add.isError && <Failure error={add.error} />}
    </section>}
    <section className="text-section"><div className="section-heading"><h2>Saved citations</h2>
      {isRecording(original) && <button type="button" className="secondary" disabled={add.isPending}
        onClick={() => add.mutate({ kind: "file" })}>Cite entire file</button>}</div>
      {isRecording(original) && add.isError && <Failure error={add.error} />}
      {!anchors.length && <p className="muted">No citations saved.</p>}
      <ul className="citation-list">{anchors.map((a) => <li key={a.id} id={"citation-" + a.id} className={selected?.id === a.id ? "selected-citation" : undefined}>
        <RefLink to={originalUrl(id, original.id, a.id)}>Citation {a.id} · {a.locator}</RefLink>
        {a.quote && <blockquote>{a.quote}</blockquote>}
        {a.quote && (a.kind === "text" || a.kind === "csv") &&
          <CitationAssistant id={id} original={original.id} anchor={a.id} />}
        {a.region && <SavedRegion id={id} original={original.id} anchor={a.id} region={a.region} />}
        <div className="compact-actions">
          <RefLink to={`${investigationUrl(id)}?view=findings&new=1&original=${original.id}&anchor=${a.id}`}>Use in a finding</RefLink>
          <RefLink to={newEntityUrl(id, original.id, a.id)}>Create entity</RefLink>
          <RefLink to={newRelationshipUrl(id, original.id, a.id)}>Link a relationship</RefLink>
          <RefLink to={newTimelineUrl(id, { original: original.id, anchor: a.id })}>Add timeline event</RefLink>
          <RefLink to={newPlaceUrl(id, { original: original.id, anchor: a.id })}>Add place to map</RefLink>
          <RefLink to={newWorkUrl(id, "task", original.id, a.id)}>Add task</RefLink>
          <RefLink to={newWorkUrl(id, "lead", original.id, a.id)}>Add lead</RefLink>
          <RefLink to={`${investigationUrl(id, "research")}?new=1&original=${original.id}&anchor=${a.id}`}>Add journal entry</RefLink>
          {flags && <FlagButton id={id} original={original.id} anchor={a.id} flag={flags.get(a.id)} />}
        </div>
      </li>)}</ul>
    </section>
  </>;
}

export function OriginalReader({ id, originalId }: { id: number; originalId: number }) {
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const key = [...originalsKey(id), originalId];
  const base = `${originalsPath(id)}/${originalId}`;
  const original = useQuery({ queryKey: key, queryFn: ({ signal }) => api<Original>(base, { signal }) });
  const anchors = useQuery({ queryKey: [...key, "anchors"], queryFn: ({ signal }) => loadAnchors(id, originalId, signal) });
  const flags = useEvidenceFlags(id, originalId);
  const [pendingGrant, setPendingGrant] = useState<boolean | null>(null);
  const sharing = useMutation({
    mutationFn: (allowed: boolean) => submit<Original>(base, "PATCH", { report_allowed: allowed }),
    onSuccess: (updated) => {
      client.setQueryData(key, updated);
      void client.invalidateQueries({ queryKey: ["investigations", id] });
    },
    onSettled: () => setPendingGrant(null),
  });
  if (original.isError) return <Failure error={original.error} retry={() => void original.refetch()} />;
  if (original.isPending) return <p role="status">Opening preserved original…</p>;
  const file = original.data;
  const selected = anchors.data?.find((a) => String(a.id) === params.get("anchor"));
  const flag = flags.data?.get(params.has("anchor") ? Number(params.get("anchor")) : null);
  return <article>
    <p className="parent-reference"><RefLink to={investigationUrl(id, "evidence")}>Preserved files</RefLink></p>
    <header className="page-heading"><h1>{file.title || file.filename}</h1>
      <div className="compact-actions">
        {flags.isSuccess && <FlagButton id={id} original={originalId} flag={flags.data.get(null)} />}
        <RefLink to={file.previous ? comparisonUrl(id, file.previous, file.id) : comparisonUrl(id, file.id)}>Compare files</RefLink>
        <a className="button-link" href={downloadOriginal(id, file.id)} download={file.filename}>Download original</a>
        <MoveToTrash id={id} original={file.id} title={file.title || file.filename} />
      </div>
    </header>
    <p className="metadata">{file.filename} · {fileSize(file.size)} · Version {file.version}</p>
    {file.origin_note && <p className="origin-note">{file.origin_note}
      {file.attached_to && <> <RefLink to={originalUrl(id, file.attached_to)}>Open the email</RefLink></>}</p>}
    {flags.isError && <Failure error={flags.error} retry={() => void flags.refetch()} />}
    {params.has("flag") && flags.isSuccess && <section className="text-section" aria-label="Review flag">
      <h2>Review flag</h2>
      {flag && flag.id === Number(params.get("flag"))
        ? <ul className="explorer-results"><FlagRow id={id} item={flag} /></ul>
        : <p role="status">This flag is unavailable.</p>}
    </section>}
    {anchors.isSuccess && (!params.has("anchor") || selected) && <EvidenceBacklinks
      key={`${file.id}-${selected?.id || 0}`} id={id} original={file.id} anchor={selected?.id} />}
    <details className="provenance"><summary>Capture receipt</summary>
      <dl><dt>SHA-256</dt><dd><code>{file.sha256}</code></dd>
        <dt>Captured</dt><dd>{new Date(file.captured_at || file.created_at).toLocaleString()}</dd>
        {file.publisher && <><dt>Publisher</dt><dd>{file.publisher}</dd></>}
        {file.collector && <><dt>Collector</dt><dd>{file.collector}</dd></>}
        {file.observed_at && <><dt>Observed</dt><dd>{new Date(file.observed_at).toLocaleString()}</dd></>}
        {file.published_at && <><dt>Published</dt><dd>{new Date(file.published_at).toLocaleString()}</dd></>}
        {file.url && <><dt>Source</dt><dd><a href={file.url} target="_blank" rel="noreferrer">{file.url}</a></dd></>}
        {file.previous && <><dt>Earlier capture</dt><dd><RefLink to={originalUrl(id, file.previous)}>Open previous version</RefLink></dd></>}
        {file.source_reference && <><dt>Evidence reference</dt><dd><RefLink to={`?view=references&item=${file.source_reference}`}>Open reference</RefLink></dd></>}
      </dl>
      <button className="secondary" onClick={() => setParams({ original: String(file.id), recapture: "1" })}>{file.kind === "dataset" ? "Import another edition" : file.kind === "wacz" ? "Import another archive version" : "Save another capture"}</button>
    </details>
    {file.limitations && <p className="capture-limit"><strong>Capture limitations</strong> {file.limitations}</p>}
    <label className="check-line"><input type="checkbox" checked={pendingGrant ?? file.report_allowed} disabled={pendingGrant !== null}
      onChange={(e) => { setPendingGrant(e.target.checked); sharing.mutate(e.target.checked); }} />Allow citations from this original in shared reports</label>
    {sharing.isError && <Failure error={sharing.error} />}
    {file.kind === "browser" && <CapturedPage id={id} originalId={file.id} />}
    {file.kind === "browser" && <PageWatches id={id} source={file.id} url={file.url} />}
    {anchors.isSuccess && (file.kind === "file" || file.kind === "browser") &&
      <RegionReader key={`${file.id}-${selected?.id || 0}-${params.get("visual")}`} id={id} file={file} selected={selected} />}
    {isRecording(file) && anchors.isSuccess && <RecordingPlayer key={file.id} id={id} file={file} selected={selected} />}
    {hasScannedPages(file) && <FileRecognition key={file.id} id={id} file={file} />}
    {isPhoto(file) && anchors.isSuccess && <PhotoDetails id={id} file={file} anchors={anchors.data} />}
    {isEmail(file) && <EmailAttachments key={file.id} id={id} original={file.id} />}
    {isWebArchive(file) && (!params.has("anchor") || selected) && <ArchiveReplay id={id} original={file.id} citationPage={selected?.page} />}
    {file.kind === "dataset" && anchors.isSuccess && <DatasetReader id={id} original={file} selected={selected} />}
    <SourceReview id={id} original={file} />
    {anchors.isPending && <p role="status">Loading citations…</p>}
    {anchors.isError && <Failure error={anchors.error} retry={() => void anchors.refetch()} />}
    {anchors.isSuccess && <>
      {params.has("anchor") && !selected && <p role="status">This citation is unavailable.</p>}
      <PageReader key={file.id} id={id} original={file} anchors={anchors.data} selected={selected}
        flags={flags.isSuccess ? flags.data : undefined} />
    </>}
    {params.has("recapture") && (file.kind === "browser" || file.kind === "wacz") &&
      <SourceImport id={id} kind={file.kind} previous={file} close={() => setParams({ original: String(file.id) }, { replace: true })} />}
    {params.has("recapture") && file.kind === "file" && <OriginalImport id={id} previous={file} close={() => setParams({ original: String(file.id) }, { replace: true })} />}
  </article>;
}
