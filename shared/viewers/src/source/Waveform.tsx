import { LoadingOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "antd";
import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { api } from "@caseorg/api-client/api";
import type { PassageGroup } from "../pdf/passageMarks";
import { TimeSlider, type Player } from "./MediaPlayer";
import { barsFor, decodePeaks, placeIn, stripNote, type View } from "./peaks";

interface PeaksState {
  state: "none" | "working" | "ready" | "failed";
  reason: string;
  per_second: number | null;
  duration_s: number | null;
  peaks: string;
}

export interface Drawing {
  peaks: Uint8Array;
  perSecond: number;
}

/** A linked passage and its time in the recording. */
export interface Moment {
  group: PassageGroup;
  start: number;
  end: number;
}

/** The recording's drawn sound: asked for once when there is none, and followed while it is being made. */
export function useDrawing(code: string, label: string, version: number, video: boolean): {
  drawing: Drawing | null; length: number | null; note: ReactNode;
} {
  const qc = useQueryClient();
  const path = `proceedings/${code}/evidence/${encodeURIComponent(label)}/versions/${version}/peaks`;
  const key = ["media-peaks", code, label, version];
  const state = useQuery({
    queryKey: key, queryFn: () => api<PeaksState>(path), retry: false,
    refetchInterval: (q) => (q.state.data?.state === "working" ? 2000 : false),
  });
  // A refusal (a drive that is not connected) is told by the player itself; the plain bar stays.
  const draw = useMutation({ mutationFn: () => api<PeaksState>(path, { method: "POST" }), onSuccess: (next) => qc.setQueryData(key, next) });
  const asked = useRef(false);
  useEffect(() => {
    if (state.data?.state !== "none" || asked.current) return;
    asked.current = true;
    draw.mutate();
  }, [state.data?.state]); // eslint-disable-line react-hooks/exhaustive-deps

  const data = state.data;
  const drawing = useMemo(() => (data?.state === "ready" && data.per_second
    ? { peaks: decodePeaks(data.peaks), perSecond: data.per_second } : null), [data]);
  const note = stripNote(data?.state, data?.reason ?? "", video);
  return {
    drawing,
    length: data?.duration_s ?? null,
    note: note && (
      <>
        {note.working && <LoadingOutlined spin aria-hidden />} {note.text}
        {note.retry && <Button size="small" type="link" loading={draw.isPending} onClick={() => draw.mutate()}>Try again</Button>}
      </>
    ),
  };
}

const BAR = 4;
const HIGH = 48;

/** The bars, as one shape for each colour. Drawn again only for another part or another width. */
const Bars = memo(function Bars({ drawing, view, width }: { drawing: Drawing; view: View; width: number }) {
  const path = useMemo(() => {
    const count = Math.max(1, Math.floor(width / BAR));
    return barsFor(drawing.peaks, drawing.perSecond, view, count).map((loud, i) => {
      const h = Math.max(2, loud * HIGH);
      return `M${i * BAR} ${((HIGH - h) / 2).toFixed(1)}h2.4v${h.toFixed(1)}h-2.4z`;
    }).join("");
  }, [drawing, view, width]);
  return (
    <>
      <svg className="media-bars" viewBox={`0 0 ${width} ${HIGH}`} preserveAspectRatio="none"><path d={path} /></svg>
      <svg className="media-bars media-bars--played" viewBox={`0 0 ${width} ${HIGH}`} preserveAspectRatio="none"><path d={path} /></svg>
    </>
  );
});

/**
 * The sound as a strip: taller is louder, nothing more. The linked moments carry the same signs as in documents, at
 * least 3 px wide. The drawing is for the eye only; the slider over it is what the keyboard and a screen reader use.
 */
export function Waveform({ player, drawing, view, moments, marked }: {
  player: Player; drawing: Drawing; view: View; moments: Moment[]; marked: [number, number] | null;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => setWidth(Math.round(el.clientWidth));
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  const at = placeIn(view, player.now, player.now)?.left ?? 0;
  const mark = marked && placeIn(view, marked[0], marked[1]);
  return (
    <div ref={box} className="media-strip" style={{ "--at": `${at}%` } as CSSProperties}>
      <div aria-hidden className="media-strip__drawing">
        {width > 0 && <Bars drawing={drawing} view={view} width={width} />}
        {mark && <span className="media-moment media-moment--marked" style={{ left: `${mark.left}%`, width: `${mark.width}%` }} />}
        {moments.map((m) => {
          const place = placeIn(view, m.start, m.end);
          return place && (
            <span key={m.group.anchorId} className="media-moment" style={{ left: `${place.left}%`, width: `${place.width}%` }}>
              {m.group.linked ? <i className={`dot d-${m.group.lead.direction}`} /> : <i className="mark-tick" />}
            </span>
          );
        })}
        <span className="media-strip__now" />
      </div>
      <TimeSlider player={player} view={view} className="media-slider--over" />
    </div>
  );
}
