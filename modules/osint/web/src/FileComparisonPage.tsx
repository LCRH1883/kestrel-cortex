import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ReadableChanges, useChangePicker } from "./ArchiveChanges";
import { ArchiveReportChange } from "./ArchiveReportChange";
import { compareUrl } from "./archiveComparisonData";
import { Empty, Failure } from "./controls";
import { investigationUrl, type Investigation } from "./data";
import { fileSize, isWebArchive, loadOriginals, originalsKey, originalsPath, originalUrl, type Original } from "./evidenceData";
import { comparisonUrl, type FileComparison } from "./fileComparisonData";
import { canViewPage, VisualPage } from "./RegionReader";
import { EvidenceTabs } from "./SectionTabs";
import "./archiveComparison.css";
import "./fileComparison.css";

function FileChoice({ files, side, selected, other, onChange }: {
  files: Original[]; side: string; selected: number; other: number; onChange: (value: number) => void;
}) {
  return <label>{side} file
    <select value={selected} onChange={e => onChange(Number(e.target.value))}>
      <option value={0}>Choose a preserved file</option>
      {files.map(file => <option key={file.id} disabled={file.id === other} value={file.id}>
        {file.title || file.filename} · v{file.version} · #{file.id}
      </option>)}
    </select>
  </label>;
}

function FileDetails({ id, side, file, page, change }: {
  id: number; side: string; file: Original; page: number; change: (value: number) => void;
}) {
  return <section className="file-receipt" aria-label={side + " receipt"}>
    <RefLink to={originalUrl(id, file.id) + (file.page_count ? `&page=${page}` : "")}>
      {file.filename} · v{file.version} · #{file.id}
    </RefLink>
    <p>{fileSize(file.size)} · {new Date(file.captured_at).toLocaleString()}</p>
    {file.publisher && <p>{file.publisher}</p>}
    {file.page_count > 1 ? <label>{side} page
      <select value={page} onChange={e => change(Number(e.target.value))}>
        {Array.from({ length: file.page_count }, (_, i) =>
          <option key={i} value={i + 1}>{i + 1} of {file.page_count}</option>)}
      </select>
    </label> : <p className="muted">{file.page_count ? "1 text page" : "No extracted text"}</p>}
    {file.limitations && <p className="capture-limit">{file.limitations}</p>}
  </section>;
}

function FileResult({ id, left, right, page, otherPage }: {
  id: number; left: number; right: number; page: number; otherPage: number;
}) {
  const navigate = useNavigate();
  const [preview, setPreview] = useState(false);
  const { picker, selected, choose } = useChangePicker();
  const params = new URLSearchParams({ other_original: String(right) });
  if (page) params.set("page", String(page));
  if (otherPage) params.set("other_page", String(otherPage));
  const result = useQuery({
    queryKey: [...originalsKey(id), left, "compare", right, page, otherPage],
    queryFn: ({ signal }) => api<FileComparison>(`${originalsPath(id)}/${left}/compare?${params}`, { signal }),
    refetchOnMount: "always", refetchOnWindowFocus: "always", gcTime: 0, retry: false,
  });
  if (result.isError) return <Failure error={result.error} retry={() => void result.refetch()} />;
  if (!result.data || result.isFetching) return <p role="status">Verifying both originals and comparing the readings…</p>;
  const data = result.data;
  const same = data.left.sha256 === data.right.sha256;
  const images = canViewPage(data.left) && canViewPage(data.right);
  const bothArchives = isWebArchive(data.left) && isWebArchive(data.right);
  const align = (a: number, b: number) => navigate(comparisonUrl(id, left, right, a, b), { preventScrollReset: true });
  return <section className="archive-changes" aria-label="File changes">
    <div className="section-heading">
      <h2>{same ? "Identical file bytes" : "Different file bytes"}</h2>
      <div className="compact-actions">
        <button className="secondary" onClick={() => navigate(comparisonUrl(id, right, left, data.other_page, data.page))}>Swap files</button>
        {!!data.report_changes.length && <button className="primary" onClick={() =>
          choose(data.report_changes.length === 1 ? [data.report_changes[0].key] : [])}>Add changes to report</button>}
      </div>
    </div>
    <p className="metadata">{data.same_series ? "Two versions of the same source" : "Files from separate source histories"} · Both originals verified</p>
    <div className="archive-pair">
      <FileDetails id={id} side="Baseline" file={data.left} page={data.page} change={n => align(n, data.other_page)} />
      <FileDetails id={id} side="Comparison" file={data.right} page={data.other_page} change={n => align(data.page, n)} />
    </div>
    <details className="archive-response-details">
      <summary>SHA-256 fingerprints and sizes</summary>
      <dl className="capture-response-pair">
        {[data.left, data.right].map((file, index) => <div key={file.id}>
          <dt>{index === 0 ? "Baseline" : "Comparison"} · {file.size.toLocaleString()} bytes</dt>
          <dd><code>{file.sha256}</code></dd>
        </div>)}
      </dl>
    </details>
    {bothArchives && <p><RefLink to={compareUrl(id, left, data.page, right, data.other_page)}>Compare archived pages, resources and links</RefLink></p>}
    {images && <details className="archive-response-details" open={preview} onToggle={e => setPreview(e.currentTarget.open)}>
      <summary>View pages side by side</summary>
      {preview && <div className="archive-pair">
        {[data.left, data.right].map((file, i) => <div key={file.id}><h3>{i === 0 ? "Baseline" : "Comparison"}</h3>
          <VisualPage id={id} file={file} initialPage={i === 0 ? data.page : data.other_page} compare />
        </div>)}
      </div>}
    </details>}
    {data.left.page_count !== data.right.page_count &&
      <p className="capture-limit">The saved readings have different page counts. Align pages manually to check for shifted text.</p>}
    {data.changed_pages.length > 0 && Math.max(data.left.page_count, data.right.page_count) > 1 &&
      <div className="compact-actions file-page-jumps"><strong>Pages with different readings</strong>
        {data.changed_pages.map(number => <button className="quiet" key={number}
          aria-current={data.page === number && data.other_page === number ? "page" : undefined}
          onClick={() => align(number, number)}>{number}</button>)}
      </div>}
    <ReadableChanges text={data.text} />
    {!!data.left.page_count && !!data.right.page_count &&
      <p className="muted">Comparing baseline page {data.page} with comparison page {data.other_page}. Spacing and layout are ignored.</p>}
    {picker && <ArchiveReportChange id={id} data={data} selected={selected} choose={choose} refresh={() => void result.refetch()} />}
  </section>;
}

export function FileComparisonPage({ investigation }: { investigation: Investigation }) {
  const id = investigation.id;
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const left = Number(params.get("left")), right = Number(params.get("right"));
  const page = Number(params.get("page")), otherPage = Number(params.get("other_page"));
  const files = useQuery({ queryKey: originalsKey(id), queryFn: ({ signal }) => loadOriginals(id, signal),
    refetchOnMount: "always", refetchOnWindowFocus: "always" });
  const missing = [left, right].some(pk => pk && !files.data?.some(file => file.id === pk));
  return <div className="reading-width archive-comparison file-comparison">
    <p className="parent-reference"><RefLink to={investigationUrl(id)}>{investigation.title}</RefLink></p>
    <header className="page-heading"><h1>Compare files</h1></header>
    <EvidenceTabs id={id} comparison />
    {files.isError && <Failure error={files.error} retry={() => void files.refetch()} />}
    {files.isPending && <p role="status">Loading preserved files…</p>}
    {files.isSuccess && <>
      <p>Choose two saved originals to compare their contents and cite the changes.</p>
      <div className="archive-pair">
        <FileChoice files={files.data} side="Baseline" selected={left} other={right}
          onChange={pk => navigate(comparisonUrl(id, pk, right))} />
        <FileChoice files={files.data} side="Comparison" selected={right} other={left}
          onChange={pk => navigate(comparisonUrl(id, left, pk))} />
      </div>
      {missing ? <p role="alert">One of these originals is unavailable. Choose another file.</p> :
        files.data.length < 2 ? <Empty title="Save at least two files to compare them" /> :
        left > 0 && right > 0 && <FileResult id={id} key={`${left}-${right}-${page}-${otherPage}`}
          left={left} right={right} page={page} otherPage={otherPage} />}
    </>}
  </div>;
}
