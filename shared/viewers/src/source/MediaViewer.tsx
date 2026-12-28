import { AiIcon, CaretRightOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input } from "antd";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent } from "react";
import { api, fileUrl } from "@caseorg/api-client/api";
import { groupUses } from "../pdf/passageMarks";
import type { Anchor, EvidenceUse } from "../pdf/types";
import { MediaLines } from "./MediaLines";
import { MediaPlayer, usePlayer, type Player } from "./MediaPlayer";
import { keyAction, shortClock, SKIP_S, type KeyTarget } from "./mediaKeys";
import { PassageBar } from "./PassageBar";
import { useReadOnly } from "./readOnly";
import { clock, mediaSpan, rangeLabel, timedWords, wordsIn, type StoredSegment, type TimedWord, type WordEdits } from "./mediaWords";
import { TranscriptReviewBar, useTranscriptPatch } from "./MediaTranscriptReview";
import { closeView, CLOSE_S, nextView, type View } from "./peaks";
import { useDrawing, Waveform, type Moment } from "./Waveform";
import type { ReaderModel, SectionPending } from "./types";
import "../pdf/pdf.css";
import "./source.css";
import "./media.css";

interface TranscriptState {
  engine_available: boolean;
  job: { job_id: string; status: string; status_label: string; error: string; model: string; done_s?: number; total_s?: number | null } | null;
  transcript: {
    id: number;
    status: string;
    status_label: string;
    language: string;
    text: string;
    segments: StoredSegment[];
    duration_s: number | null;
    model_name: string;
    word_edits: WordEdits;
    checked_by: string;
    checked_at: string | null;
  } | null;
}

interface Props {
  code: string;
  model: ReaderModel;
  focus?: Anchor;
  uses?: EvidenceUse[];
  defaultClaim?: string;
}

/** What has the keyboard, for the player's keys. */
function keyTarget(el: Element): KeyTarget {
  if (el.matches("input[type='range']")) return "slider";
  if (el.matches("input, textarea, select, [contenteditable='true']")) return "field";
  if (el.matches("[data-line-time]")) return "line";
  return el.matches("button, a, [role='button']") ? "control" : "other";
}

/**
 * Audio and video evidence: the recording and its controls, its transcript under it, which keeps up with the sound,
 * and a moment to cite ("0:06.0–0:14.5"), marked with Start and End or from one line to another. A cited moment opened
 * from elsewhere plays from its start.
 */
export function MediaViewer({ code, model, focus, uses, defaultClaim }: Props) {
  const { label, version: v } = model;
  const readOnly = useReadOnly();
  const root = useRef<HTMLDivElement>(null);
  const [mark, setMark] = useState<{ start: number; end: number | null } | null>(null);
  const base = `proceedings/${code}/evidence/${encodeURIComponent(label)}/versions/${v}/transcript`;
  const state = useQuery({
    queryKey: ["media-transcript", code, label, v],
    queryFn: () => api<TranscriptState>(base),
    refetchInterval: (q) => (["queued", "running"].includes(q.state.data?.job?.status ?? "") ? 3000 : false),
  });
  const video = model.kind === "video";
  const sound = useDrawing(code, label, v, video);
  const player = usePlayer(fileUrl(code, label, v, "original"), state.data?.transcript?.duration_s ?? sound.length);
  const { now, seek } = player;
  const words = useMemo(
    () => timedWords(state.data?.transcript?.segments ?? [], state.data?.transcript?.word_edits),
    [state.data?.transcript],
  );
  const moments = useMemo<Moment[]>(() => groupUses(uses, defaultClaim).flatMap((group) => {
    const at = group.lead.segments[0] as unknown as { start_s?: number; end_s?: number } | undefined;
    return typeof at?.start_s === "number" && typeof at.end_s === "number" ? [{ group, start: at.start_s, end: at.end_s }] : [];
  }), [uses, defaultClaim]);
  // On a long recording the strip can show two minutes at a time; those move on with the sound.
  const [close, setClose] = useState<View | null>(null);
  const shown = nextView(close, now, player.duration);
  const [from, to] = shown;
  const view = useMemo<View>(() => [from, to], [from, to]);
  useEffect(() => setClose((c) => c && view), [view]);
  const focusSpan = mediaSpan(focus?.locator);

  useEffect(() => {
    if (focusSpan) seek(focusSpan[0], true);
  }, [focus?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const target = e.target as Element;
    if (!root.current?.contains(target)) return; // a menu or a window opened from here
    const action = keyAction(e.key, keyTarget(target), e.metaKey || e.ctrlKey || e.altKey);
    if (!action) return;
    e.preventDefault();
    if (action === "toggle") player.toggle();
    else if (action === "back" || action === "forward") player.skip(action === "back" ? -SKIP_S : SKIP_S);
    else {
      const from = target.closest("[data-line]") ?? root.current.querySelector("[data-line][aria-current]");
      const next = Number(from?.getAttribute("data-line") ?? -1) + (action === "line-up" ? -1 : 1);
      root.current.querySelector<HTMLElement>(`[data-line-time="${Math.max(0, next)}"]`)?.focus();
    }
  }

  // Safari's engine (the Mac app) gives a clicked button no keyboard focus, so the keys would not work after Play.
  function keepKeys(e: MouseEvent<HTMLDivElement>) {
    const box = root.current;
    if (box?.contains(e.target as Element) && !box.contains(document.activeElement)) box.focus({ preventScroll: true });
  }

  const range = mark && mark.end != null && mark.end > mark.start ? { start: mark.start, end: mark.end } : null;
  const span: [number, number] | null = range && [range.start, range.end];
  const pending: SectionPending | null = range
    ? {
        key: `media:${range.start.toFixed(1)}-${range.end.toFixed(1)}`,
        preview: `${rangeLabel(range.start, range.end)}${words.length ? ` ${wordsIn(words, range.start, range.end)}` : ""}`,
        body: { label, version: v, time: [Number(range.start.toFixed(1)), Number(range.end.toFixed(1))] },
      }
    : null;

  return (
    <div ref={root} className="src-viewer media-viewer" tabIndex={-1} onKeyDown={onKeyDown} onClick={keepKeys}>
      <MediaPlayer player={player} video={video} label={label} note={sound.note}
        strip={sound.drawing && player.duration ? <Waveform player={player} drawing={sound.drawing} view={view} moments={moments} marked={span} /> : undefined}
        view={sound.drawing ? view : undefined}
        more={!sound.drawing || player.duration <= CLOSE_S ? [] : [close
          ? { key: "all", label: "Show the whole recording", onSelect: () => setClose(null) }
          : { key: "close", label: "Show two minutes around here", onSelect: () => setClose(closeView(now, player.duration)) }]}
        marking={readOnly ? undefined : {
          start: mark && mark.end === null ? mark.start : null,
          onStart: () => setMark({ start: now, end: null }),
          onEnd: () => mark && setMark({ ...mark, end: now }),
        }} />
      {focusSpan && (
        <div className="src-note" role="note">
          <span>
            Opened citation {rangeLabel(focusSpan[0], focusSpan[1])}
            {focus?.quote ? `: “${focus.quote}”` : ""}
            {focus?.transcript_change && " The transcript has changed since these words were saved."}
          </span>
          <Button size="small" type="link" icon={<CaretRightOutlined aria-hidden />} onClick={() => seek(focusSpan[0], true)}>
            Play from {clock(focusSpan[0])}
          </Button>
        </div>
      )}
      <TranscriptPane base={base} code={code} label={label} v={v} state={state.data} error={state.error} words={words}
        player={player} focusSpan={focusSpan} marked={span} moments={moments} readOnly={readOnly}
        onMark={(r) => !readOnly && setMark(r)} />
      <PassageBar code={code} defaultClaim={defaultClaim} pending={pending} foot={range ? rangeLabel(range.start, range.end) : ""}
        onClear={() => setMark(null)} />
    </div>
  );
}

interface PaneProps {
  base: string;
  code: string;
  label: string;
  v: number;
  state?: TranscriptState;
  error: Error | null;
  words: TimedWord[];
  player: Player;
  focusSpan: [number, number] | null;
  marked: [number, number] | null;
  moments: Moment[];
  onMark: (range: { start: number; end: number }) => void;
  readOnly: boolean;
}

function TranscriptPane({ base, code, label, v, state, error, words, player, focusSpan, marked, moments, onMark, readOnly }: PaneProps) {
  const qc = useQueryClient();
  const [language, setLanguage] = useState("");
  const start = useMutation({
    mutationFn: () => api<TranscriptState>(base, { method: "POST", body: JSON.stringify({ language }) }),
    onSuccess: (next) => qc.setQueryData(["media-transcript", code, label, v], next),
  });
  const stop = useMutation({
    mutationFn: () => api<TranscriptState>(base, { method: "DELETE" }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["media-transcript", code, label, v] }),
  });
  const patch = useTranscriptPatch(base, ["media-transcript", code, label, v]);
  const [editing, setEditing] = useState(false);

  if (error) return <Alert type="error" showIcon banner title={`Could not load the transcript: ${error.message}`} />;
  if (!state) return null;
  const t = state.transcript;
  const job = state.job;
  const working = job && (job.status === "queued" || job.status === "running");
  return (
    <div className="media-viewer__transcript" aria-label="Transcript">
      <header className="media-viewer__head">
        <h2>Transcript</h2>
        <span role="status">
          {t
            ? <span className="ai-icon-line" title={`Written on this computer by the speech model ${t.model_name}${t.language ? ` (${t.language})` : ""}. ${t.status_label}.`}>
                <AiIcon aria-hidden /> Written by AI. The recording is the evidence.
              </span>
            : working
              ? `${job.status_label}: making a transcript on this computer…${job.done_s
                ? ` ${shortClock(job.done_s)}${job.total_s ? ` of ${shortClock(job.total_s)}` : ""} done.` : ""}`
              : "None yet."}
          {job?.status === "failed" && (job.error === "Stopped." ? " Stopped." : ` Last try failed: ${job.error}`)}
          {job?.status === "failed" && !!job.done_s
            && ` ${shortClock(job.done_s)} is done. Start again in the same language to go on from there.`}
        </span>
        {!readOnly && !t && !working && (
          <span className="media-viewer__make">
            <Input size="small" placeholder="Language (auto)" aria-label="Language code"
              value={language} onChange={(e) => setLanguage(e.target.value)} />
            <Button size="small" disabled={!state.engine_available} loading={start.isPending} onClick={() => start.mutate()}>
              Make transcript
            </Button>
          </span>
        )}
        {!readOnly && working && (
          <span className="media-viewer__make"><Button size="small" loading={stop.isPending} onClick={() => stop.mutate()}>Stop</Button></span>
        )}
        {t && !readOnly && (
          <TranscriptReviewBar status={t.status} checkedBy={t.checked_by} edits={Object.keys(t.word_edits ?? {}).length}
            editing={editing} onEditing={setEditing} patch={patch} />
        )}
      </header>
      {start.error && <Alert type="error" showIcon banner title={(start.error as Error).message} />}
      {!state.engine_available && !t && (
        <Alert type="info" showIcon banner title="The speech-to-text engine is not installed on this installation." />
      )}
      {!t && !working && state.engine_available && !readOnly && (
        <p className="media-viewer__none">
          A transcript is written on this computer. The sound does not leave it. You can mark and link a moment without one.
        </p>
      )}
      {t && (
        <MediaLines words={words} now={player.now} moments={moments} cited={focusSpan} marked={marked} editing={editing} moved={player.moved}
          onPlay={(at) => player.seek(at, true)} onMark={onMark}
          onEdit={(w, text) => patch.mutate({ edit: { segment: w.segment, word: w.word, text } })} />
      )}
    </div>
  );
}
