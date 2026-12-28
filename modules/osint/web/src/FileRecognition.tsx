import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { api } from "@caseorg/api-client/http";
import { Failure } from "./controls";
import { submit } from "./data";
import { originalsKey, originalsPath, type Original } from "./evidenceData";

interface Progress {
  state: "none" | "running" | "stalled" | "stopped" | "done" | "failed";
  page_count?: number | null; done?: number; with_text?: number; blank?: number; failed?: number; limited?: boolean;
}

/** Single images already have the button beside their preview. */
export const hasScannedPages = (file: Original) => file.kind === "file" && /\.(pdf|tiff?)$/i.test(file.filename);

const pages = (count: number) => `${count.toLocaleString()} ${count === 1 ? "page" : "pages"}`;

function Outcome({ data }: { data: Progress }) {
  const { page_count: total = 0, with_text = 0, blank = 0, failed = 0 } = data;
  return <p>Readable text on {with_text.toLocaleString()} of {pages(total ?? 0)}.
    {blank > 0 && ` No text found on ${pages(blank)}.`}{failed > 0 && ` ${pages(failed)} could not be read.`}
    {data.limited && " Only the first 2,000 pages were checked."}</p>;
}

export function FileRecognition({ id, file }: { id: number; file: Original }) {
  const client = useQueryClient();
  const path = `${originalsPath(id)}/${file.id}/recognition`;
  const key = [...originalsKey(id), file.id, "recognition"];
  const progress = useQuery({ queryKey: key, queryFn: ({ signal }) => api<Progress>(path, { signal }),
    refetchInterval: query => query.state.data?.state === "running" ? 2000 : false });
  const act = useMutation({
    mutationFn: (action: "start" | "stop") => submit<Progress>(path, "POST", { action }),
    onSuccess: data => client.setQueryData(key, data),
  });
  const state = progress.data?.state;
  const before = useRef(state);
  useEffect(() => {
    // The recognized pages now appear in search, alerts and beside the preview.
    if (before.current === "running" && state && state !== "running") {
      void client.invalidateQueries({ queryKey: ["investigations", id], predicate: q => !q.queryKey.includes("recognition") });
    }
    before.current = state;
  }, [client, id, state]);
  if (progress.isError) return <Failure error={progress.error} retry={() => void progress.refetch()} />;
  if (!progress.data || (state === "none" && file.text_status === "ready")) return null;
  const { page_count: total, done = 0 } = progress.data;
  const button = (action: "start" | "stop", label: string) =>
    <button type="button" className="secondary" disabled={act.isPending} onClick={() => act.mutate(action)}>{label}</button>;
  return <section className="text-section">
    <h2>Text recognition</h2>
    {state === "none" && <><p className="muted">Some or all pages have no readable text. Recognition runs in the background on this computer,
      in English and Korean, and skips pages that already have text.</p>{button("start", "Recognize text in the whole file")}</>}
    {state === "running" && <div role="status"><p>{total ? `Recognizing text · ${done.toLocaleString()} of ${pages(total)} done` : "Waiting to start…"}</p>
      <progress className="recognition-progress" max={total ?? 1} value={total ? done : undefined} aria-label="Pages done" />
      <p className="muted">You can keep working or leave this page.</p>{button("stop", "Stop")}</div>}
    {(state === "stopped" || state === "stalled") && <><p>{state === "stopped" ? "Stopped" : "Interrupted"}
      {total ? ` after ${done.toLocaleString()} of ${pages(total)}.` : " before the first page."}</p>{button("start", "Continue")}</>}
    {state === "done" && <><Outcome data={progress.data} />
      <p className="muted">Recognition can make mistakes. Check a line against its image before you cite it.</p>
      {!!progress.data.failed && button("start", "Try unread pages again")}</>}
    {state === "failed" && <><p>This file could not be opened for text recognition. It may be damaged, password protected or too large.</p>
      {button("start", "Try again")}</>}
    {act.isError && <Failure error={act.error} />}
  </section>;
}
