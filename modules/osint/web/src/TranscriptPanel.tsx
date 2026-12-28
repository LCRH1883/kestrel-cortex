import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { shortClock } from "@caseorg/viewers/source/mediaKeys";
import { Failure } from "./controls";
import { submit } from "./data";
import { originalsKey, originalsPath } from "./evidenceData";
import { SpeechSetup } from "./SpeechSetup";
import { TranscriptReview } from "./TranscriptReview";
import { TranscriptLines } from "./TranscriptLines";
import { readingLabel, transcriptQuery, type Moment, type Reading, type TranscriptAction, type TranscriptPage,
  type TranscriptQuery } from "./transcriptData";
import "./transcript.css";

interface Props {
  id: number; fileId: number; line?: number; position: number; selection?: Moment;
  cue: (moment: Moment) => void;
}

function Progress({ reading, stop, busy }: { reading: Reading; stop: () => void; busy: boolean }) {
  const { done_ms: done, total_ms: total } = reading;
  return <div className="transcript-status">
    <div role="status">
      <strong>{readingLabel(reading)}</strong>
      <progress className="recognition-progress" max={total ?? 1} value={total ? done : undefined} aria-label="Recording transcribed" />
      {done ? `Transcribed ${shortClock(done / 1000)}` + (total ? " of " + shortClock(total / 1000) : "") : "Waiting for the first lines…"}
      <p className="muted">You can leave this page. Finished lines are saved as you go.</p>
    </div>
    <button className="secondary" type="button" disabled={busy} onClick={stop}>Stop transcription</button>
  </div>;
}

export function TranscriptPanel({ id, fileId, line, position, selection, cue }: Props) {
  const cache = useQueryClient();
  const [options, setOptions] = useState<TranscriptQuery>({ line });
  const [configure, setConfigure] = useState(false);
  const path = `${originalsPath(id)}/${fileId}/transcript`;
  const key = [...originalsKey(id), fileId, "transcript"];
  const query = useQuery({
    queryKey: [...key, options], gcTime: 0,
    queryFn: ({ signal }) => api<TranscriptPage>(path + transcriptQuery(options), { signal }),
    refetchInterval: query => query.state.data?.readings.some(r => r.state === "running") ? 2000 : false,
  });
  const act = useMutation({
    mutationFn: (action: TranscriptAction) => submit<TranscriptPage>(path, "POST", action),
    onSuccess: result => {
      const next = { reading: result.selected! };
      cache.setQueryData([...key, next], result);
      setOptions(next);
      setConfigure(false);
    },
  });
  const open = (reading: number) => {
    setConfigure(false);
    setOptions({ reading });
    act.reset();
  };
  const data = query.data;
  const current = data?.readings.find(r => r.id === data.selected);
  const running = data?.readings.find(r => r.state === "running");
  const lines = data?.readings.reduce((sum, r) => sum + r.line_count, 0);
  const previous = useRef(lines);
  useEffect(() => {
    if (lines === undefined) return;
    if (previous.current !== undefined && previous.current < lines) {
      void cache.invalidateQueries({ queryKey: ["investigations", id], predicate: q =>
        q.queryKey.includes("search") || q.queryKey.includes("review") });
    }
    previous.current = lines;
  }, [cache, id, lines]);

  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  if (!data) return <p role="status">Opening transcript…</p>;
  const interrupted = current && ["stopped", "stalled", "failed"].includes(current.state);
  return <section className="text-section transcript" aria-label="Machine transcript">
    <div className="section-heading">
      <h2>Machine transcript</h2>
      {current && !running && !interrupted && <button type="button" className="quiet" aria-expanded={configure}
        onClick={() => setConfigure(value => !value)}>{configure ? "Close settings" : "New transcript"}</button>}
    </div>
    {data.readings.length > 1 && <label className="transcript-picker">Saved transcripts
      <select value={current?.id} disabled={act.isPending} onChange={e => open(Number(e.target.value))}>
        {data.readings.map(row => <option key={row.id} value={row.id}>{readingLabel(row)}
          {row.state === "done" ? "" : " · " + row.state}</option>)}
      </select>
    </label>}
    {running && <Progress reading={running} busy={act.isPending} stop={() =>
      act.mutate({ action: "stop", reading: running.id, run: running.run })} />}
    {current && interrupted && <p role="status" className="transcript-warning">
      {current.error || (current.state === "stalled" ? "Transcription interrupted." : "Transcription stopped.")}
      {current.done_ms > 0 && ` Saved through ${shortClock(current.done_ms / 1000)}.`}
    </p>}
    {!running && (!current || interrupted || configure) && <SpeechSetup key={current?.id} current={current}
      readings={data.readings} busy={act.isPending} act={act.mutate} open={open} />}
    {act.isError && <Failure error={act.error} />}
    {current && current.state === "done" && !current.line_count &&
      <p role="status">No speech detected. Try another language or model under New transcript.</p>}
    {current && current.line_count > 0 && <>
      <p className="muted transcript-hint">{data.readings.length === 1 && !running && readingLabel(current) + " · "}
        Select a line to set the time range above. Check the audio before citing it.</p>
      <TranscriptReview path={path} data={data} selection={selection} />
      <TranscriptLines key={`${current.id}-${data.page}-${options.q ?? ""}`} options={options}
        data={data} change={setOptions} position={position} selection={selection} cue={cue} />
    </>}
  </section>;
}
