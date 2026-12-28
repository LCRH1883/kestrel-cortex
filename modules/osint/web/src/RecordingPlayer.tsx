import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { apiUrl } from "@caseorg/api-client/http";
import { parseTime } from "@caseorg/viewers/source/mediaKeys";
import { clock } from "@caseorg/viewers/source/mediaWords";
import { Failure } from "./controls";
import { submit } from "./data";
import { TranscriptPanel } from "./TranscriptPanel";
import { preciseTime, type Moment } from "./transcriptData";
import { downloadOriginal, isSound, originalsKey, originalsPath, type Anchor, type Original } from "./evidenceData";

// The player's own controls already skip ten seconds.
const STEPS = [-1, 1];

/** The whole recording and a moment of it to cite. A cited moment opened from elsewhere is ready to play. */
export function RecordingPlayer({ id, file, selected }: { id: number; file: Original; selected?: Anchor }) {
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const linkedLine = Number(params.get("line")) || undefined;
  const media = useRef<HTMLMediaElement | null>(null);
  const pendingSeek = useRef<number | undefined>(undefined);
  const [now, setNow] = useState(0);
  const [length, setLength] = useState(0);
  const [failed, setFailed] = useState(false);
  const cited = selected?.kind === "media" ? selected : undefined;
  const [from, setFrom] = useState(cited ? preciseTime(cited.start!) : "");
  const [to, setTo] = useState(cited ? preciseTime(cited.end!) : "");
  const [stopAt, setStopAt] = useState<number>();
  const base = `${originalsPath(id)}/${file.id}`;
  const add = useMutation({
    mutationFn: (moment: { start: number; end: number }) => submit<Anchor>(base + "/anchors", "POST", { kind: "media", ...moment }),
    onSuccess: anchor => {
      client.setQueryData<Anchor[]>([...originalsKey(id), file.id, "anchors"], (old = []) =>
        [...old.filter(a => a.id !== anchor.id), anchor]);
      setParams({ original: String(file.id), anchor: String(anchor.id) });
    },
  });
  const seek = (seconds: number, play = false) => {
    if (!media.current) return;
    media.current.currentTime = Math.max(0, Math.min(seconds, length || seconds));
    if (play) void media.current.play().catch(() => undefined);
  };
  const cue = useCallback(({ start, end }: Moment) => {
    setFrom(preciseTime(start));
    setTo(preciseTime(end));
    setStopAt(undefined);
    setNow(start / 1000);
    const element = media.current;
    element?.pause();
    if (element && element.readyState >= 1) element.currentTime = start / 1000;
    else pendingSeek.current = start / 1000;
    element?.scrollIntoView({ block: "nearest" });
  }, []);
  useEffect(() => {
    if (cited) cue({ start: cited.start!, end: cited.end! });
  }, [cited, cue]);

  useEffect(() => {
    if (stopAt === undefined) return;
    // The player reports its time only a few times a second, too coarse to stop where the moment ends.
    const timer = setInterval(() => {
      const at = media.current?.currentTime ?? 0;
      if (at < stopAt) return;
      setStopAt(undefined);
      // Someone who jumped far past the moment wants to go on listening.
      if (at < stopAt + 1) media.current?.pause();
    }, 20);
    return () => clearInterval(timer);
  }, [stopAt]);

  const start = parseTime(from), end = parseTime(to);
  // Times are written to a tenth, so the last one can round just past the end.
  const inside = (time: number | null) => time !== null && (!length || time <= length + 0.1);
  const valid = inside(start) && inside(end) && start! < end!;
  const moment = valid ? { start: Math.round(start! * 1000), end: Math.round(end! * 1000) } : undefined;
  const props = {
    ref: (element: HTMLMediaElement | null) => { media.current = element; },
    src: apiUrl(base + "/recording"), controls: true, preload: "metadata",
    onLoadedMetadata: () => {
      const element = media.current;
      if (!element) return;
      setLength(Number.isFinite(element.duration) ? element.duration : 0);
      if (pendingSeek.current !== undefined) element.currentTime = pendingSeek.current;
      pendingSeek.current = undefined;
    },
    onTimeUpdate: () => setNow(media.current?.currentTime ?? 0),
    onSeeked: () => setNow(media.current?.currentTime ?? 0),
    onError: () => setFailed(true),
  };
  return <><section className="text-section recording-player"><h2>Recording</h2>
    {failed ? <div role="alert"><p>This recording could not be opened. This computer may not support its format, or the file could not be verified.</p>
      <a className="button-link" href={downloadOriginal(id, file.id)} download={file.filename}>Download original</a></div> : <>
      {isSound(file) ? <audio {...props} aria-label={`Audio ${file.title || file.filename}`} />
        : <video {...props} playsInline aria-label={`Video ${file.title || file.filename}`} />}
      <div className="compact-actions">
        <span className="recording-time">{clock(now)}{length > 0 && ` of ${clock(length)}`}</span>
        {STEPS.map(step => <button key={step} type="button" className="quiet" disabled={!length} onClick={() => seek((media.current?.currentTime ?? 0) + step)}
          aria-label={`${step < 0 ? "Back" : "Forward"} 1 second`}>{step < 0 ? "−1 s" : "+1 s"}</button>)}
      </div>
    </>}
    <form onSubmit={event => { event.preventDefault(); if (moment) add.mutate(moment); }}>
      <div className="compact-actions recording-moment">
        <label>From<input value={from} onChange={e => setFrom(e.target.value)} placeholder="0:00.0" size={9} /></label>
        <button type="button" className="secondary" disabled={!length} onClick={() => setFrom(clock(media.current?.currentTime ?? 0))}>Start here</button>
        <label>To<input value={to} onChange={e => setTo(e.target.value)} placeholder="0:00.0" size={9} /></label>
        <button type="button" className="secondary" disabled={!length} onClick={() => setTo(clock(media.current?.currentTime ?? 0))}>End here</button>
        <button type="button" className="quiet" disabled={!valid || !length} onClick={() => { setStopAt(end!); seek(start!, true); }}>Play moment</button>
        <button className="primary" disabled={!valid || add.isPending}>Cite this moment</button>
      </div>
      {from && to && !valid && <p role="status">Write times inside the recording, such as 5:24, with the end after the start.</p>}
    </form>
    {add.isError && <Failure error={add.error} />}
  </section>
    <TranscriptPanel key={linkedLine ?? 0} id={id} fileId={file.id} line={linkedLine} position={Math.round(now * 1000)}
      selection={moment} cue={cue} />
  </>;
}
