import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { Failure } from "./controls";
import { originalsKey, originalsPath } from "./evidenceData";
import type { CaptureDetail } from "./importData";

export function CapturedPage({ id, originalId }: { id: number; originalId: number }) {
  const [replay, setReplay] = useState(false);
  const capture = useQuery({ queryKey: [...originalsKey(id), originalId, "browser-capture"], queryFn: ({ signal }) =>
    api<CaptureDetail>(`${originalsPath(id)}/${originalId}/browser-capture`, { signal }) });
  return <section className="text-section"><div className="section-heading"><h2>Captured browser page</h2>
    {capture.isSuccess && <a className="button-link" href={capture.data.html_url} download>Download captured HTML</a>}
  </div>
    {capture.isFetching && <p role="status">Opening browser capture…</p>}
    {capture.isError && <Failure error={capture.error} retry={() => void capture.refetch()} />}
    {capture.isSuccess && capture.data.replay_url && <details className="provenance" onToggle={e => setReplay(e.currentTarget.open)}>
      <summary>View saved page</summary>
      {replay && <iframe className="capture-replay" src={capture.data.replay_url} title="Saved page" sandbox="" referrerPolicy="no-referrer" />}
    </details>}
    {capture.isSuccess && !capture.isFetching && (capture.data.screenshot_url ? <figure className="capture-image">
      <figcaption>Browser viewport · {new Date(capture.data.captured_at).toLocaleString()}</figcaption>
      <img src={capture.data.screenshot_url} alt={`Captured viewport of ${capture.data.title || capture.data.url}`} />
      <a href={capture.data.screenshot_url + "?download=1"} download>Download screenshot</a>
    </figure> : <p className="muted">The viewport screenshot was unavailable when this page was captured.</p>)}
  </section>;
}
