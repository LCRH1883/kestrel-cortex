import { BackgroundWork } from "./BackgroundWork";
import { EvidenceAnalysis } from "./EvidenceAnalysis";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PlusOutlined, RightOutlined } from "@caseorg/ui/icons";
import { Empty, Failure } from "./controls";
import { displayDate, investigationUrl, type Investigation } from "./data";
import { fileSize, originalUrl, originalsKey, originalsPath, readingSuffix, type Original } from "./evidenceData";
import { OriginalImport } from "./OriginalImport";
import { OriginalReader } from "./OriginalReader";
import { DatasetList } from "./PublicRecords";
import { SourceImport } from "./SourceImport";
import { EvidenceTabs } from "./SectionTabs";
import { ArchiveComparisonPage } from "./ArchiveComparisonPage";
import { SaveSearchButton } from "./SaveSearch";
import { SourceDirectory } from "./SourceDirectory";
import { FileComparisonPage } from "./FileComparisonPage";

type ListedOriginal = Original & { match_page?: number | null; match_visual?: number | null; match_transcript?: number | null };

function matchLabel(row: ListedOriginal) {
  if (row.match_page) return "Text on page " + row.match_page;
  if (row.match_visual) return "OCR page " + row.match_visual;
  return row.match_transcript ? "Machine transcript" : displayDate(row.created_at);
}

export function EvidencePage({ investigation }: { investigation: Investigation }) {
  const id = investigation.id;
  const [params, setParams] = useSearchParams();
  const file = Number(params.get("original"));
  const datasets = params.get("view") === "datasets";
  const directory = params.get("view") === "sources";
  const comparison = params.get("view") === "compare-files";
  const importing = params.get("import");
  const query = params.get("q")?.trim() || "";
  const listParams = new URLSearchParams(datasets ? { view: "datasets" } : query ? { q: query } : {});
  function openImport(kind: string) { const next = new URLSearchParams(listParams); next.set("import", kind); setParams(next); }
  function closeImport() { setParams(listParams, { replace: true }); }
  const originals = useQuery({
    queryKey: query ? [...originalsKey(id), "search", query] : originalsKey(id),
    queryFn: async ({ signal }) => (await api<{ originals: ListedOriginal[] }>(
      originalsPath(id) + (query ? "?" + new URLSearchParams({ q: query }) : ""), { signal },
    )).originals,
    enabled: !file && !datasets && !directory && !comparison && params.get("compare") !== "1",
  });
  if (params.get("compare") === "1") return <ArchiveComparisonPage id={id} />;
  if (directory) return <SourceDirectory investigation={investigation} />;
  if (comparison) return <FileComparisonPage investigation={investigation} />;
  if (file) return <div className="reading-width"><OriginalReader key={file} id={id} originalId={file} /></div>;
  return <div className="reading-width">
    <p className="parent-reference"><RefLink to={investigationUrl(id)}>{investigation.title}</RefLink></p>
    <header className="page-heading"><h1>Evidence</h1><div className="compact-actions">
      {!datasets && <button className="secondary" onClick={() => openImport("browser")}>Browser capture</button>}
      {!datasets && <button className="secondary" onClick={() => openImport("wacz")}>Import WACZ</button>}
      <button className={datasets ? "primary" : "secondary"} onClick={() => openImport("dataset")}>Import CSV</button>
      {!datasets && <button className="primary" onClick={() => openImport("1")}><PlusOutlined /> Save original file</button>}
    </div></header>
    <EvidenceTabs id={id} datasets={datasets} />
    {datasets ? <DatasetList id={id} /> : <>
    {!query && originals.isSuccess && <BackgroundWork key={"jobs-" + id} id={id} files={originals.data} />}
    {!query && originals.isSuccess && !originals.isFetching && <EvidenceAnalysis key={id} id={id} files={originals.data} />}
    <form role="search" id="original-search" onSubmit={(event) => {
      event.preventDefault();
      const q = String(new FormData(event.currentTarget).get("q") || "").trim();
      setParams(q ? { q } : {});
    }}>
      <label>Search original files<input key={query} type="search" name="q" maxLength={160} defaultValue={query}
        placeholder="Title, filename, publisher, text or transcript" /></label>
    </form>
    <div className="compact-actions"><button className="secondary" type="submit" form="original-search">Search</button>
      {query && <><SaveSearchButton id={id} query={query} /><RefLink to={investigationUrl(id, "evidence")}>Clear search</RefLink></>}
    </div>
    {originals.isFetching && <p role="status">Loading original files…</p>}
    {originals.isError && <Failure error={originals.error} retry={() => void originals.refetch()} />}
    {originals.isSuccess && !originals.isFetching && (originals.data.length ? <ul className="index-list">
      {originals.data.map((row) => <li key={row.id}><RefLink to={originalUrl(id, row.id) + readingSuffix(row.match_page, row.match_visual, row.match_transcript)}>
        <span className="row-main"><strong>{row.title || row.filename}</strong><span>{row.filename} · {fileSize(row.size)} · Version {row.version}</span></span>
        <span className="row-meta">{matchLabel(row)}</span><RightOutlined />
      </RefLink></li>)}
    </ul> : query ? <Empty title="No matching originals" />
      : <Empty title="No original files yet">Save a file to preserve its bytes, inspect its capture receipt and cite it in a finding.</Empty>)}
    </>}
    {(importing === "browser" || importing === "dataset" || importing === "wacz") && <SourceImport id={id} kind={importing} close={closeImport} />}
    {importing === "1" && <OriginalImport id={id} reference={Number(params.get("reference")) || undefined} close={closeImport} />}
  </div>;
}
