import { countLabel } from "./countLabel";
import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { originalUrl, originalsPath, uploadLimit } from "./evidenceData";

interface Item {
  file: File; request: string; status: "Queued" | "Staged" | "Saved" | "Duplicate" | "Failed" | "Too large";
  original?: number; error?: string;
}
interface Batch { investigation: number; items: Item[] }

// Mounted in the signed-in shell. Navigation keeps the queue running. Signing out releases all files.
export function BulkImport({ investigation }: { investigation?: number }) {
  const location = useLocation();
  const client = useQueryClient();
  const [batch, setBatch] = useState<Batch>();
  const [background, setBackground] = useState(false);
  const [paused, setPaused] = useState(false);
  const [shown, setShown] = useState(false);
  const pending = batch?.items.find(item => item.status === "Queued");
  const onEvidence = !!investigation && location.pathname.endsWith("/evidence");
  const id = batch?.investigation;
  const running = useRef(false);
  useEffect(() => {
    if (!id || !pending || paused || running.current) return;
    const controller = new AbortController();
    running.current = true;
    const body = new FormData();
    body.set("file", pending.file);
    body.set("request_id", pending.request);
    const path = pending.file.webkitRelativePath;
    body.set("limitations", path ? "Folder import · " + path.slice(0, 3900) : "Multiple file import");
    function finish(update: Partial<Item>) {
      if (controller.signal.aborted) return;
      running.current = false;
      setBatch(prev => prev && { ...prev, items: prev.items.map(item => item === pending ? { ...item, ...update } : item) });
    }
    void api<{ id: number; saved: boolean; queued?: boolean }>(originalsPath(id) + "?bulk=1" + (background ? "&background=1" : ""), {
      method: "POST", body, signal: controller.signal,
    }).then(result => {
      if (result.queued) {
        finish({ status: "Staged" });
        void client.invalidateQueries({ queryKey: ["investigations", id, "jobs"] });
        return;
      }
      finish({ status: result.saved ? "Saved" : "Duplicate", original: result.id });
      if (!controller.signal.aborted && result.saved)
        void client.invalidateQueries({ queryKey: ["investigations", id], refetchType: "none" });
    }).catch(error => finish({ status: "Failed", error: error.message }));
    return () => { running.current = false; controller.abort(); };
  }, [id, pending, client, paused, background]);
  useEffect(() => {
    if (id && (!pending || paused)) void client.invalidateQueries({ queryKey: ["investigations", id] });
  }, [id, pending, paused, client]);
  if (!onEvidence && !batch) return null;
  const count = (state: Item["status"]) => batch?.items.filter(i => i.status === state).length ?? 0;
  function select(files: FileList | null) {
    if (!investigation || !files?.length) return;
    setPaused(true);
    setBatch({ investigation, items: Array.from(files, file => ({
      file, request: crypto.randomUUID(), status: file.size > uploadLimit(file.name) ? "Too large" : "Queued",
    })) });
  }
  return <details className="reading-width provenance" open={shown} onToggle={e => setShown(e.currentTarget.open)}>
    <summary>Folder &amp; multiple file import {batch && "· Investigation #" + id + " · " + count("Saved") +
      " saved · " + count("Staged") + " staged · " + countLabel(count("Duplicate"), "duplicate") + " · " + count("Queued") + " queued · " +
      (count("Too large") + count("Failed")) + " skipped or failed" + (pending && paused ? " · paused" : "")}</summary>
    {!batch ? <>
      <label className="check-line"><input type="checkbox" checked={background} onChange={e => setBackground(e.target.checked)} />
        Queue uploads for background import</label>
      <p>Staged files are held in the local database until processed or discarded. Keep the window open until staging finishes.</p>
      <p>Review the selection before importing. Folder paths are recorded in capture notes. Use the dedicated importers for structured CSV and WACZ files.</p>
      <div className="compact-actions">
        <label>Folder<input type="file" multiple ref={input => { input?.setAttribute("webkitdirectory", ""); }} onChange={e => select(e.target.files)} /></label>
        <label>Files<input type="file" multiple onChange={e => select(e.target.files)} /></label>
      </div>
    </> : <>
      <p>{background ? "Once all files are staged, you can close this window. Check Background work for results." :
        "Keep this window open. You can navigate while files are read."} Identical readable originals are skipped.
        Pausing may leave the current file saved. Resume safely checks it again.</p>
      <div className="compact-actions">
        {pending && <button className="primary" onClick={() => setPaused(!paused)}>{paused ? "Start or resume" : "Pause"}</button>}
        {!!count("Failed") && (!pending || paused) && <button onClick={() => {
          setBatch({ ...batch, items: batch.items.map(i => i.status === "Failed" ? { ...i, status: "Queued", error: "" } : i) });
          setPaused(false);
        }}>Retry failed</button>}
        {(!pending || paused) && <button onClick={() => setBatch(undefined)}>{pending ? "Discard queue" : "Dismiss"}</button>}
      </div>
      <ol className="batch-items">{batch.items.map(i => <li key={i.request}>
        {i.file.webkitRelativePath || i.file.name} · {i.original ?
          <RefLink to={originalUrl(batch.investigation, i.original)}>{i.status}</RefLink> : i.status}
        {i.error && " · " + i.error}
      </li>)}</ol>
    </>}
  </details>;
}
