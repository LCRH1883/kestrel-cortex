import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { archiveTime, captureLabel, compareUrl, relatedCapture, replayUrl, useArchiveManifest } from "./archiveComparisonData";
import { ArchiveChanges } from "./ArchiveChanges";
import { ArchiveCatalogChanges } from "./ArchiveCatalogChanges";
import { Failure } from "./controls";
import { investigationUrl } from "./data";
import { isWebArchive, loadOriginals, originalsKey, type Original } from "./evidenceData";
import type { ArchivePage } from "./importData";
import "./archiveComparison.css";

function positive(raw: string | null) {
  return raw && /^[1-9]\d*$/.test(raw) && Number.isSafeInteger(Number(raw)) ? Number(raw) : undefined;
}

function ArchivePicker({ id, side, archives, source, page, catalog, excluded, onSource, onPage }: {
  id: number; side: "Baseline" | "Comparison"; archives: Original[]; source?: Original;
  page?: ArchivePage; catalog: ReturnType<typeof useArchiveManifest>; excluded?: number;
  onSource: (id: number) => void; onPage: (number: number) => void;
}) {
  const manifest = catalog.isSuccess && !catalog.isFetching ? catalog.data : undefined;
  return <fieldset className="archive-choice"><legend>{side}</legend>
    <label>Archive<select aria-label={side + " archive"} value={source?.id ?? ""} onChange={e => onSource(Number(e.target.value))}>
      {!source && <option value="" disabled>Choose an archive</option>}
      {archives.map(file => <option key={file.id} value={file.id}>{file.title && file.title !== file.filename ? file.title + " · " : ""}
        {file.filename} · v{file.version} · #{file.id}</option>)}
    </select></label>
    {source && (catalog.isError ? <Failure error={catalog.error} retry={() => void catalog.refetch()} /> :
      !manifest ? <p role="status">Opening archive…</p> : <>
        <label>Capture<select aria-label={side + " capture"} value={page?.number ?? ""} onChange={e => onPage(Number(e.target.value))}>
          {!page && <option value="" disabled>Choose a capture</option>}
          {manifest.pages.map(p => <option key={p.number} value={p.number} disabled={p.number === excluded}>{captureLabel(p)}</option>)}
        </select></label>
        {!manifest.pages.length && <p>This archive contains no replayable pages.</p>}
        {page && <><p className="capture-address">{page.url}</p>
          <p className="metadata"><time dateTime={page.captured_at} title={page.captured_at}>{archiveTime(page.captured_at)}</time>
            {page.inferred && " · Discovered in recorded responses"}</p>
          <RefLink to={replayUrl(id, source.id, page.number)}>Open {side.toLowerCase()} capture</RefLink></>}
      </>)}
  </fieldset>;
}

function catalogData(query: ReturnType<typeof useArchiveManifest>) {
  return query.isSuccess && !query.isFetching ? query.data : undefined;
}

function ComparePair({ id, archives }: { id: number; archives: Original[] }) {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const source = archives.find(file => file.id === positive(params.get("original")));
  const leftCatalog = useArchiveManifest(id, source?.id);
  const left = catalogData(leftCatalog);
  const leftPage = params.has("page") ? left?.pages.find(p => p.number === positive(params.get("page"))) : left?.pages[0];
  const suggestedVisit = left && leftPage && relatedCapture(left.pages, leftPage, true);
  const relatedArchive = archives.find(file => file.id === source?.previous) ?? archives.find(file => file.previous === source?.id);
  let other = archives.find(file => file.id === positive(params.get("other_original")));
  if (!params.has("other_original") && left && source) {
    other = suggestedVisit ? source : relatedArchive ??
      (left.pages.length > 1 ? source : archives.find(file => file.id !== source.id) ?? source);
  }
  const same = !!source && source.id === other?.id;
  const rightCatalog = useArchiveManifest(id, same ? undefined : other?.id);
  const right = same ? left : catalogData(rightCatalog);
  let rightPage: ArchivePage | undefined;
  if (right && leftPage) {
    rightPage = params.has("other_page") ? right.pages.find(p => p.number === positive(params.get("other_page")))
      : relatedCapture(right.pages, leftPage, same) ?? right.pages.find(p => !same || p.number !== leftPage.number);
  }
  const validPair = !!(source && leftPage && other && rightPage && (!same || leftPage.number !== rightPage.number));
  const canonical = validPair && source && leftPage && other && rightPage &&
      (!params.has("other_page") || !params.has("other_original") || !params.has("page"))
    ? compareUrl(id, source.id, leftPage.number, other.id, rightPage.number) : undefined;
  useEffect(() => {
    if (canonical) navigate(canonical, { replace: true });
  }, [canonical, navigate]);

  function changeLeft(file: number, number?: number) {
    const collides = file === other?.id && number === rightPage?.number;
    navigate(compareUrl(id, file, number, other?.id, collides ? undefined : rightPage?.number));
  }

  return <>
    {validPair && <a href="#capture-changes" className="archive-jump">Jump to changes</a>}
    <div className="archive-pair">
      <ArchivePicker id={id} side="Baseline" archives={archives} source={source} page={leftPage} catalog={leftCatalog}
        onSource={file => changeLeft(file)} onPage={number => source && changeLeft(source.id, number)} />
      {source && <ArchivePicker id={id} side="Comparison" archives={archives} source={other} page={rightPage} catalog={same ? leftCatalog : rightCatalog}
        excluded={same ? leftPage?.number : undefined}
        onSource={file => navigate(compareUrl(id, source.id, leftPage?.number, file))}
        onPage={number => other && navigate(compareUrl(id, source.id, leftPage?.number, other.id, number))} />}
    </div>
    {!source || (left && !leftPage) || (params.has("other_original") && !other) ||
      (right && params.has("other_page") && !rightPage) ?
      <p role="status">A selected archive or capture is unavailable. Choose another to continue.</p> :
      validPair && source && leftPage && other && rightPage ? <>
        <button type="button" className="secondary" onClick={() => navigate(compareUrl(id, other.id, rightPage.number, source.id, leftPage.number))}>
          Swap captures</button>
        {leftPage.address_key !== rightPage.address_key && <p className="capture-limit">These captures have different page addresses.</p>}
        <div id="capture-changes" tabIndex={-1}><ArchiveChanges id={id} left={source.id} page={leftPage.number} right={other.id} otherPage={rightPage.number}>
          {!same && left && right && <ArchiveCatalogChanges id={id} baselineId={source.id} comparisonId={other.id}
            baseline={left} comparison={right} />}
        </ArchiveChanges></div>
      </> : left && right && <p role="status">Choose two different captures. You can use another visit in this archive or a second archive.</p>}
  </>;
}

export function ArchiveComparisonPage({ id }: { id: number }) {
  const sources = useQuery({
    queryKey: [...originalsKey(id), "archive-options"],
    queryFn: async ({ signal }) => (await loadOriginals(id, signal)).filter(isWebArchive),
    refetchOnMount: "always", refetchOnWindowFocus: "always", gcTime: 0,
  });
  return <div className="reading-width archive-comparison">
    <p className="parent-reference"><RefLink to={investigationUrl(id, "evidence")}>Preserved files</RefLink></p>
    <header className="page-heading"><h1>Compare captures</h1></header>
    {sources.isError ? <Failure error={sources.error} retry={() => void sources.refetch()} /> :
      sources.isFetching || !sources.data ? <p role="status">Checking available archives…</p> :
        <ComparePair id={id} archives={sources.data} />}
  </div>;
}
