import { countLabel } from "./countLabel";
import { useEffect, useRef, useState, type PointerEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { apiUrl } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { submit } from "./data";
import { originalUrl, originalsKey, originalsPath, type Anchor, type Original, type Region } from "./evidenceData";
import { RedactedPages, type Marked } from "./RedactedPages";
import { PageOcr } from "./PageOcr";
import "./regionReader.css";

type Box = Pick<Region, "x" | "y" | "width" | "height">;
const fields = ["x", "y", "width", "height"] as const;
const empty = { x: 0, y: 0, width: 0, height: 0 };
export const canViewPage = (file: Original) => file.kind === "browser" ||
  (file.kind === "file" && /\.(pdf|png|jpe?g|tiff?|webp|hei[cf]|hif)$/i.test(file.filename));

export function SavedRegion({ id, original, anchor, region, report }: {
  id: number; original: number; anchor: number; region: Region; report?: boolean;
}) {
  const [failed, setFailed] = useState(false);
  const url = apiUrl(`${originalsPath(id)}/${original}/anchors/${anchor}/region${report ? "?report=1" : ""}`);
  return failed ? <p role="alert">This saved image selection could not be verified or loaded.</p> :
    <img className="saved-region" loading={report ? "eager" : "lazy"} src={url} onError={() => setFailed(true)}
      alt={`Cited region ${anchor}, ${region.width} by ${region.height} pixels`} />;
}

async function loadPage(path: string, signal: AbortSignal) {
  const response = await fetch(apiUrl(path), { signal, credentials: "same-origin", cache: "no-store" });
  const digest = response.headers.get("X-Preview-SHA256");
  const count = Number(response.headers.get("X-Page-Count"));
  if (!response.ok || !digest || !count) throw new Error(response.status === 400
    ? "No preview for this page. Use a readable PDF, a still image up to 50 megapixels or a capture with a screenshot."
    : "This page could not be verified or opened.");
  return { blob: await response.blob(), digest, count };
}

function ImageSelection({ id, file, page, path, blob, digest, region, selectedId, compare, masks, setMasks, onSelection }: {
  masks: Box[]; setMasks: (masks: Box[]) => void; onSelection: (active: boolean) => void;
  id: number; file: Original; page: number; path: string; blob: Blob; digest: string; region?: Region | null; selectedId?: number; compare: boolean;
}) {
  const client = useQueryClient();
  const [, setParams] = useSearchParams();
  const [url, setUrl] = useState("");
  useEffect(() => {
    const src = URL.createObjectURL(blob);
    setUrl(src);
    return () => URL.revokeObjectURL(src);
  }, [blob]);
  const [{ w, h }, setSize] = useState({ w: 0, h: 0 });
  const [box, setBox] = useState<Box>(region && region.preview_sha256 === digest
    ? { x: region.x, y: region.y, width: region.width, height: region.height } : empty);
  useEffect(() => onSelection(box.width > 0 || box.height > 0), [box, onSelection]);
  const redacted = new URLSearchParams({ preview: digest });
  for (const mask of masks) redacted.append("box", fields.map(key => mask[key]).join(","));
  const frame = useRef<HTMLDivElement>(null);
  const start = useRef<{ x: number; y: number; pointer: number } | null>(null);
  const add = useMutation({
    mutationFn: (area: Box) => submit<Anchor>(path, "POST", { ...area, preview_sha256: digest }),
    onSuccess: (anchor) => {
      client.setQueryData<Anchor[]>([...originalsKey(id), file.id, "anchors"], (old = []) =>
        [...old.filter(a => a.id !== anchor.id), anchor]);
      void client.invalidateQueries({ queryKey: originalsKey(id), predicate: q => q.queryKey.includes("repeats") });
      setParams({ original: String(file.id), anchor: String(anchor.id) });
    },
  });
  function position(e: PointerEvent<HTMLImageElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(w, Math.round((e.clientX - rect.left) * w / rect.width))),
      y: Math.max(0, Math.min(h, Math.round((e.clientY - rect.top) * h / rect.height))),
    };
  }
  function move(e: PointerEvent<HTMLImageElement>) {
    const origin = start.current;
    if (!origin || origin.pointer !== e.pointerId) return;
    const { x, y } = position(e);
    setBox({ x: Math.min(x, origin.x), y: Math.min(y, origin.y),
      width: Math.abs(x - origin.x), height: Math.abs(y - origin.y) });
  }
  const valid = fields.every(key => Number.isInteger(box[key])) && box.x >= 0 && box.y >= 0 &&
    box.width > 0 && box.height > 0 && box.x + box.width <= w && box.y + box.height <= h;
  return <>
    {!compare && <p className="muted">Drag over the preview or enter pixel coordinates from the top left.
      {w > 0 && ` Preview size ${w} × ${h}.`} Only the selected area appears in a report.</p>}
    {region && <p role="status">Region saved. <a href={"#citation-" + selectedId}>Go to saved citation</a></p>}
    {region && region.preview_sha256 !== digest &&
      <p role="status">The rendering has changed. See the original selection under Saved citations.</p>}
    {url && <div ref={frame} className={compare ? "region-preview" : "region-preview selectable-region"}>
      <img src={url} alt={`${file.title || file.filename} · page ${page}`} draggable={false}
        onLoad={e => setSize({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
        onPointerDown={e => {
          if (compare || !w || e.button !== 0 || !e.isPrimary || add.isPending) return;
          e.currentTarget.setPointerCapture(e.pointerId);
          start.current = { ...position(e), pointer: e.pointerId };
          move(e);
        }}
        onPointerMove={move} onPointerUp={e => { move(e); start.current = null; }}
        onLostPointerCapture={() => { start.current = null; }} />
      {masks.map((mask, index) => <span key={index} className="redaction-mask" style={{
        left: 100 * mask.x / w + "%", top: 100 * mask.y / h + "%",
        width: 100 * mask.width / w + "%", height: 100 * mask.height / h + "%",
      }} />)}
      {valid && <span className="region-box" style={{
        left: `${100 * box.x / w}%`, top: `${100 * box.y / h}%`,
        width: `${100 * box.width / w}%`, height: `${100 * box.height / h}%`,
      }} />}
    </div>}
    {!compare && <div className="compact-actions region-coordinates">
      {fields.map(key => <label key={key}>{key[0].toUpperCase() + key.slice(1)}
        <input type="number" min={key === "x" || key === "y" ? 0 : 1} max={key === "x" || key === "width" ? w : h}
          disabled={add.isPending} value={Number.isFinite(box[key]) ? box[key] : ""}
          onChange={e => setBox({ ...box, [key]: e.currentTarget.valueAsNumber })} /></label>)}
      <button className="primary" disabled={!valid || add.isPending || masks.length > 0} onClick={() => add.mutate(box)}>Cite selected region</button>
      <button className="quiet" disabled={!w || add.isPending} onClick={() => setBox({ x: 0, y: 0, width: w, height: h })}>Select full page</button>
      <button className="quiet" disabled={add.isPending} onClick={() => setBox(empty)}>Clear selection</button>
      {!valid && (box.width > 0 || box.height > 0) && <span role="status">Keep the selection inside the page.</span>}
    </div>}
    {!compare && <div className="compact-actions">
      <button disabled={!valid || masks.length >= 40 || !file.report_allowed || add.isPending}
        onClick={() => { setMasks([...masks, box]); setBox(empty); }}>Redact selection</button>
      {!file.report_allowed && <span>Enable report sharing for this original to export a redacted copy.</span>}
      {masks.length > 0 && <>
        <button onClick={() => setMasks(masks.slice(0, -1))}>Undo redaction</button>
        <span>{countLabel(masks.length, "black box", "black boxes")} · This page only. Saved citations and the original stay unchanged.</span>
        {valid ? <span>Redact or clear the current selection before downloading.</span> :
          file.report_allowed && <a className="button-link" download href={apiUrl(path + "/redacted.png?" + redacted)}>
            Download redacted PNG</a>}
      </>}
    </div>}
    {add.isError && <Failure error={add.error} />}
    {!compare && w > 0 && <PageOcr key={path + digest} id={id} path={path} digest={digest} select={({ x, y, width, height }) => {
      setBox({ x, y, width, height });
      requestAnimationFrame(() => frame.current?.querySelector(".region-box")?.scrollIntoView({ block: "center" }));
    }} />}
  </>;
}

export function VisualPage({ id, file, selected, compare = false, initialPage = 1 }: {
  id: number; file: Original; selected?: Anchor; compare?: boolean; initialPage?: number;
}) {
  const [page, setPage] = useState(selected?.page || initialPage);
  const [marked, setMarked] = useState<Marked>({});
  const [selection, setSelection] = useState(false);
  const path = `${originalsPath(id)}/${file.id}/visual/${page}`;
  const image = useQuery({
    queryKey: [...originalsKey(id), file.id, "visual", page],
    queryFn: ({ signal }) => loadPage(path, signal), retry: false, gcTime: 0,
  });
  if (image.isError) return <>
    <Failure error={image.error} retry={() => void image.refetch()} />
    {page > 1 && <button onClick={() => setPage(1)}>Return to first page</button>}
  </>;
  const panel = !compare && file.report_allowed && /\.pdf$/i.test(file.filename) &&
    <RedactedPages id={id} source={file.id} marked={marked} go={setPage} disabled={selection || !image.data} />;
  if (!image.data) return <>{panel}<p role="status">Verifying and rendering page {page}…</p></>;
  const { count, digest, blob } = image.data;
  return <>
    {panel}
    {panel && !marked[page]?.boxes.length && <label className="check-line">
      <input type="checkbox" checked={marked[page]?.digest === digest}
        onChange={e => {
          const next = { ...marked };
          if (e.target.checked) next[page] = { digest, boxes: [] }; else delete next[page];
          setMarked(next);
        }} />
      I reviewed page {page}. Include this page without redactions in the PDF.
    </label>}
    {count > 1 && <div className="compact-actions">
      <button className="quiet" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous image</button>
      {count > 200 ? <form onSubmit={e => {
        e.preventDefault();
        setPage(Number(new FormData(e.currentTarget).get("page")));
      }}><label>Page <input name="page" type="number" key={page} defaultValue={page} required min={1} max={count} /></label>
        <button className="quiet">Go to page</button></form> : <label>Page <select value={page} onChange={e => setPage(Number(e.target.value))}>
        {Array.from({ length: count }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}
      </select></label>} of {count}
      <button className="quiet" disabled={page === count} onClick={() => setPage(page + 1)}>Next image</button>
    </div>}
    <ImageSelection key={`${page}-${digest}`} id={id} file={file} page={page} path={path} blob={blob}
      masks={marked[page]?.digest === digest ? marked[page].boxes : []}
      setMasks={boxes => setMarked(prev => {
        const next = { ...prev };
        if (boxes.length) next[page] = { digest, boxes }; else delete next[page];
        return next;
      })} onSelection={setSelection}
      digest={digest} selectedId={selected?.id} region={page === selected?.page ? selected.region : null} compare={compare} />
    {compare && <RefLink to={originalUrl(id, file.id) + `&visual=${page}`}>Cite a region on this page</RefLink>}
  </>;
}

export function RegionReader({ id, file, selected }: { id: number; file: Original; selected?: Anchor }) {
  const [params] = useSearchParams();
  const target = Number(params.get("visual"));
  const initialPage = Number.isSafeInteger(target) && target > 0 ? target : 1;
  const [open, setOpen] = useState(!!selected?.region || target > 0);
  if (!canViewPage(file) && !selected?.region) return null;
  return <details className="provenance region-reader" open={open} onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>View {file.kind === "browser" ? "screenshot" : "image or PDF"} and cite a region</summary>
    {open && <VisualPage key={file.id} id={id} file={file} selected={selected} initialPage={initialPage} />}
  </details>;
}
