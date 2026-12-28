import { useState, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { Failure } from "./controls";
import type { Investigation } from "./data";
import { clearHandoff, receiveHandoff } from "./captureHandoff";
import { InvestigationEditor } from "./InvestigationEditor";
import { SourceImport } from "./SourceImport";

export function CaptureHandoffPage() {
  const navigate = useNavigate();
  const [transfer, setTransfer] = useState<Awaited<ReturnType<typeof receiveHandoff>>>();
  const [target, setTarget] = useState(0);
  const [review, setReview] = useState(false);
  const [creating, setCreating] = useState(false);
  const list = useQuery({ queryKey: ["investigations"], queryFn: async ({ signal }) =>
    (await api<{ investigations: Investigation[] }>("investigations", { signal })).investigations });
  useEffect(() => { let active = true; void receiveHandoff().then(value => { if (active) setTransfer(value); }); return () => { active = false; }; }, []);
  const cancel = () => { clearHandoff(); navigate("/investigations", { replace: true }); };
  return <div className="reading-width"><header className="page-heading"><h1>Save browser capture</h1></header>
    {!transfer && <p role="status">Receiving the captured page…</p>}
    {transfer?.error && <p role="alert" className="failure">{transfer.error}</p>}
    {list.isError && <Failure error={list.error} retry={() => void list.refetch()} />}
    {transfer?.file && <>
      <label>Destination investigation<select value={target} onChange={e => setTarget(Number(e.target.value))}>
        <option value={0}>Choose investigation</option>{list.data?.map(inv => <option value={inv.id} key={inv.id}>{inv.title}</option>)}
      </select></label>
      {list.isPending && <p role="status">Loading investigations…</p>}
      <div className="compact-actions"><button className="primary" disabled={!target} onClick={() => setReview(true)}>Review capture</button>
        <button className="secondary" onClick={() => setCreating(true)}>New investigation</button></div>
      {review && target > 0 && <SourceImport id={target} kind="browser" suppliedFile={transfer.file} destination={list.data?.find(inv => inv.id === target)?.title} onSaved={clearHandoff} close={() => setReview(false)} />}
      {creating && <InvestigationEditor close={() => setCreating(false)} onSaved={inv => { setTarget(inv.id); setCreating(false); }} />}
    </>}
    <button className="quiet" onClick={cancel}>Return to investigations</button>
  </div>;
}
