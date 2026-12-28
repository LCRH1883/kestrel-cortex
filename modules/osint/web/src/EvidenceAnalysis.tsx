import { countLabel } from "./countLabel";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { submit } from "./data";
import { entityUrl } from "./entityData";
import { originalUrl, originalsPath, readingSuffix, type Original } from "./evidenceData";

type Check = { state: "verified" | "unavailable" | "failed"; checked?: string };
function Integrity({ id, files }: { id: number; files: Original[] }) {
  const [checks, setChecks] = useState<Record<number, Check>>({});
  const [running, setRunning] = useState(false);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  async function check() {
    const controller = new AbortController();
    active.current = controller;
    setChecks({});
    setRunning(true);
    for (const file of files) {
      let result: Check;
      try {
        result = await api<Check>(originalsPath(id) + "/" + file.id + "/integrity", { signal: controller.signal });
      } catch { result = { state: "failed" }; }
      if (controller.signal.aborted) break;
      setChecks(prev => ({ ...prev, [file.id]: result }));
    }
    setRunning(false);
  }
  const verified = files.filter(file => checks[file.id]?.state === "verified").length;
  const completed = files.filter(file => checks[file.id]).length;
  return <details className="provenance">
    <summary>Evidence integrity</summary>
    <p>Recalculate SHA-256 from every listed original. A mismatch or missing file is marked unavailable.
      Open a file to review its capture history.</p>
    <div className="compact-actions">
      {running ? <button onClick={() => active.current?.abort()}>Stop</button> :
        <button disabled={!files.length} onClick={() => void check()}>Verify {countLabel(files.length, "file")}</button>}
      <output>{verified} verified · {completed - verified} {completed - verified === 1 ? "needs" : "need"} attention · {files.length - completed} unchecked</output>
    </div>
    <ul className="dashboard-list">{files.map(file => {
      const result = checks[file.id];
      return <li key={file.id}>
        <RefLink to={originalUrl(id, file.id)}>{file.filename} · v{file.version}</RefLink> · {result?.state ?? "Unchecked"}
        {result?.checked && " · " + new Date(result.checked).toLocaleString()}
        <div className="sha-value"><code>{file.sha256}</code></div>
      </li>;
    })}</ul>
  </details>;
}

export interface Candidate {
  reading: "text" | "ocr" | "speech"; page_id: number; original: number; page: number; start: number; category: string; value: string; context: string;
}
export function Suggestion({ id, row }: { id: number; row: Candidate }) {
  const client = useQueryClient();
  const [ignored, ignore] = useState(false);
  const [confirmed, confirm] = useState(false);
  const speech = row.reading === "speech", scan = row.reading === "ocr";
  const location = speech ? readingSuffix(null, null, row.page_id) : scan ? readingSuffix(null, row.page) : readingSuffix(row.page);
  const approval = useMutation({
    mutationFn: () => submit<{ id: number }>("investigations/" + id + "/suggestions", "POST", { ...row, confirmed }),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["investigations", id], refetchType: "none" }),
  });
  if (ignored) return null;
  return <li>
    <strong>{row.value}</strong> · {row.category} · <RefLink newTab to={originalUrl(id, row.original) + location}>
      Original #{row.original}, {speech ? "transcript line" : "page"} {row.page}</RefLink>
    <p className="preserve">{row.context}</p>
    {approval.isSuccess ? <RefLink to={entityUrl(id, approval.data.id)}>Open cited entity</RefLink> :
      <div className="compact-actions">
        {(speech || scan) && <label className="check-line"><input type="checkbox" checked={confirmed}
          onChange={e => confirm(e.target.checked)} />{speech ? "I checked the recording" : "I checked the source pixels"}</label>}
        <button disabled={approval.isPending || ((speech || scan) && !confirmed)} onClick={() => approval.mutate()}>Approve and cite</button>
        <button disabled={approval.isPending} onClick={() => ignore(true)}>Skip</button>
      </div>}
    {approval.isError && <Failure error={approval.error} />}
  </li>;
}

type Scan = { items: Candidate[]; next: { after: number; offset: number } | null; unavailable: number };
export function Suggestions({ id, files }: { id: number; files: Original[] }) {
  const [open, setOpen] = useState(false);
  const [reading, setReading] = useState("text");
  const [original, setOriginal] = useState("");
  const [cursor, setCursor] = useState("");
  const params = new URLSearchParams(cursor);
  params.set("reading", reading);
  if (original) params.set("original", original);
  const scan = useQuery({
    queryKey: ["investigations", id, "suggestions", params.toString()], enabled: open, gcTime: 0,
    refetchOnWindowFocus: "always", queryFn: ({ signal }) => api<Scan>("investigations/" + id + "/suggestions?" + params, { signal }),
  });
  return <details className="provenance" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Find entities in saved text</summary>
    <p>Local patterns scan up to 25 pages or transcript lines at a time. Verify each match before approval.
      OCR cites the image region and speech cites the recording interval.</p>
    <div className="compact-actions">
    <select aria-label="Reading to scan" value={reading} onChange={e => { setReading(e.target.value); setCursor(""); }}>
      <option value="text">Document text</option><option value="ocr">Recognized text</option>
      <option value="speech">Machine transcripts</option>
    </select>
    <select aria-label="Scan original" value={original} onChange={e => { setOriginal(e.target.value); setCursor(""); }}>
      <option value="">All readable originals</option>
      {files.map(file => <option value={file.id} key={file.id}>{file.filename} · v{file.version}</option>)}
    </select>
    </div>
    {scan.isFetching && <p role="status">Checking saved text…</p>}
    {scan.isError && <Failure error={scan.error} />}
    {open && scan.isSuccess && !scan.isFetching && <>
      <p role="status">{countLabel(scan.data.items.length, "suggestion")} in this batch · {countLabel(scan.data.unavailable, "unavailable file")}</p>
      <ul className="dashboard-list">{scan.data.items.map(row =>
        <Suggestion key={row.reading + "-" + row.page_id + "-" + row.start} id={id} row={row} />)}</ul>
      <div className="compact-actions">
        {cursor && <button onClick={() => setCursor("")}>First batch</button>}
        {scan.data.next && <button onClick={() => setCursor("after=" + scan.data.next!.after + "&offset=" + scan.data.next!.offset)}>Next batch</button>}
      </div>
    </>}
  </details>;
}

export function EvidenceAnalysis({ id, files }: { id: number; files: Original[] }) {
  return <><Integrity id={id} files={files} /><Suggestions id={id} files={files} /></>;
}
