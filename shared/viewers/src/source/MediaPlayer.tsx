import {
  CaretRightOutlined, DownloadOutlined, MutedOutlined, PauseOutlined, ReloadOutlined, RewindOutlined,
  SoundOutlined,
} from "@caseorg/ui/icons";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { Alert, Button, Input, Modal, Popover, Slider } from "antd";
import { useCallback, useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { parseTime, shortClock, SKIP_S, SLIDER_STEP_S, SPEEDS, spokenTime } from "./mediaKeys";
import { clock } from "./mediaWords";

const SPEED_KEY = "caseorg:media-speed";

/** What stops a recording from playing: a kind this computer cannot play, or the server's own words. */
type Trouble = { cannotPlay: true } | { cannotPlay: false; text: string };

function savedSpeed(): number {
  try {
    const n = Number(localStorage.getItem(SPEED_KEY));
    return SPEEDS.includes(n) ? n : 1;
  } catch {
    return 1;
  }
}

/** One recording being played: where it is, how fast, and moving about in it. `known`: its length from the transcript. */
export function usePlayer(src: string, known?: number | null) {
  const el = useRef<HTMLMediaElement | null>(null);
  const [now, setNow] = useState(0);
  const [length, setLength] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [trouble, setTrouble] = useState<Trouble | null>(null);
  const [speed, setSpeedState] = useState(savedSpeed);
  const [volume, setVolumeState] = useState(100);
  const [moved, setMoved] = useState(0);
  const duration = length || known || 0;

  const apply = useCallback(() => {
    if (!el.current) return;
    el.current.defaultPlaybackRate = speed;
    el.current.playbackRate = speed;
    el.current.preservesPitch = true;
  }, [speed]);
  useEffect(apply, [apply]);

  const seek = useCallback((t: number, play = false) => {
    const media = el.current;
    if (!media) return;
    setMoved((n) => n + 1);
    const go = () => {
      const end = Number.isFinite(media.duration) ? media.duration : Infinity;
      media.currentTime = Math.min(Math.max(0, t), end);
      setNow(media.currentTime);
      if (play) void media.play().catch(() => undefined); // the browser may ask for a click first
    };
    if (media.readyState >= 1) go();
    else media.addEventListener("loadedmetadata", go, { once: true });
  }, []);

  const failed = async () => {
    // The player only says "no". Ask the server whether the file itself is the trouble, for example a drive that is
    // not connected; when the file is there, this computer cannot play its kind.
    try {
      const answer = await fetch(src, { headers: { Range: "bytes=0-0" }, credentials: "same-origin" });
      if (answer.ok) return setTrouble({ cannotPlay: true });
      const body = (await answer.json().catch(() => null)) as { detail?: string } | null;
      setTrouble({ cannotPlay: false, text: body?.detail || "The recording could not be opened." });
    } catch {
      setTrouble({ cannotPlay: false, text: "The recording could not be reached." });
    }
  };

  return {
    el, now, duration, playing, trouble, speed, volume, moved, seek, src,
    toggle: () => {
      const media = el.current;
      if (!media || trouble) return;
      if (media.paused) void media.play().catch(() => undefined);
      else media.pause();
    },
    skip: (by: number) => seek((el.current?.currentTime ?? 0) + by),
    setSpeed: (n: number) => {
      setSpeedState(n);
      try {
        localStorage.setItem(SPEED_KEY, String(n));
      } catch {
        /* not remembered; still used now */
      }
    },
    setVolume: (n: number) => {
      setVolumeState(n);
      if (el.current) el.current.volume = n / 100;
    },
    retry: () => {
      setTrouble(null);
      el.current?.load();
    },
    on: {
      onLoadedMetadata: () => {
        setLength(el.current && Number.isFinite(el.current.duration) ? el.current.duration : 0);
        apply();
      },
      onDurationChange: () => setLength(el.current && Number.isFinite(el.current.duration) ? el.current.duration : 0),
      onTimeUpdate: () => setNow(el.current?.currentTime ?? 0),
      onPlay: () => setPlaying(true),
      onPause: () => setPlaying(false),
      onEnded: () => setPlaying(false),
      onError: () => void failed(),
    },
  };
}
export type Player = ReturnType<typeof usePlayer>;

/** The time as a slider: a real one, so the mouse, the keyboard and a screen reader all move it. */
export function TimeSlider({ player, view, className }: { player: Player; view?: [number, number]; className?: string }) {
  const { now, duration } = player;
  const [from, to] = view ?? [0, duration || 1];
  const at = duration ? Math.min(1, now / duration) : 0;
  return (
    <input type="range" className={`media-slider${className ? ` ${className}` : ""}`} aria-label="Time" min={from} max={to} step={0.1}
      value={Math.min(Math.max(now, from), to)} disabled={!duration || !!player.trouble}
      aria-valuetext={`${spokenTime(now)} of ${spokenTime(duration)}`} style={{ "--at": `${at * 100}%` } as CSSProperties}
      onChange={(e) => player.seek(Number(e.target.value))}
      onKeyDown={(e) => {
        const by = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key];
        if (!by || e.metaKey || e.ctrlKey || e.altKey) return;
        e.preventDefault();
        player.skip(by * SLIDER_STEP_S);
      }} />
  );
}

interface Props {
  player: Player;
  video: boolean;
  label: string;
  /** Where a moment was started, while its end is not chosen; undefined hides the marking buttons. */
  marking?: { start: number | null; onStart: () => void; onEnd: () => void };
  /** Between the picture and the controls instead of the plain slider: the drawn sound. */
  strip?: ReactNode;
  /** The part of the recording the strip shows. */
  view?: [number, number];
  /** A line under the slider, e.g. "Drawing the sound. You can play it now." */
  note?: ReactNode;
  more?: { key: string; label: string; onSelect: () => void }[];
}

/** The recording itself: the picture, the time, and one row of controls. */
export function MediaPlayer({ player, video, label, marking, strip, view, note, more = [] }: Props) {
  const { el, now, duration, playing, trouble } = player;
  const [typed, setTyped] = useState<string | null>(null);
  const [wrong, setWrong] = useState(false);
  const [keysOpen, setKeysOpen] = useState(false);

  // In full screen the picture gets the browser's own controls, since ours are not there.
  useEffect(() => {
    const change = () => {
      if (el.current) el.current.controls = document.fullscreenElement === el.current;
    };
    document.addEventListener("fullscreenchange", change);
    return () => document.removeEventListener("fullscreenchange", change);
  }, [el]);
  const fullScreen = () => {
    const media = el.current as (HTMLVideoElement & { webkitEnterFullscreen?: () => void }) | null;
    if (media?.requestFullscreen) void media.requestFullscreen().catch(() => undefined);
    else media?.webkitEnterFullscreen?.();
  };
  const go = () => {
    const t = parseTime(typed ?? "");
    if (t === null || (duration && t > duration)) return setWrong(true);
    player.seek(t);
    setTyped(null);
  };
  const leave = () => {
    setTyped(null);
    setWrong(false);
  };
  const download = `${player.src}&download=1`;

  return (
    <div className="media-viewer__player">
      {video ? (
        <video ref={(node) => { el.current = node; }} src={player.src} preload="metadata" playsInline {...player.on}
          onClick={() => { if (!el.current?.controls) player.toggle(); }} aria-label={`Video ${label}`} />
      ) : (
        <audio ref={(node) => { el.current = node; }} src={player.src} preload="metadata" {...player.on} aria-label={`Audio ${label}`} />
      )}
      {trouble && (
        <Alert type="warning" showIcon
          title={trouble.cannotPlay ? "This computer cannot play this kind of recording." : trouble.text}
          action={trouble.cannotPlay
            ? <Button size="small" icon={<DownloadOutlined aria-hidden />} href={download}>Download original</Button>
            : <Button size="small" icon={<ReloadOutlined aria-hidden />} onClick={player.retry}>Try again</Button>} />
      )}
      {strip ?? <TimeSlider player={player} />}
      <div className="media-times num">
        <span>{shortClock(view?.[0] ?? 0)}</span>
        <span className="media-times__note" role="status">{note}</span>
        <span>{duration ? shortClock(view?.[1] ?? duration) : "–"}</span>
      </div>
      <div className="media-controls">
        <Button size="small" type="text" icon={<RewindOutlined aria-hidden />} aria-label="Back 10 seconds" title="Back 10 seconds (J)"
          disabled={!!trouble} onClick={() => player.skip(-SKIP_S)}>10 s</Button>
        <Button type="primary" className="media-play" icon={playing ? <PauseOutlined /> : <CaretRightOutlined />}
          aria-label={playing ? "Pause" : "Play"} title={playing ? "Pause (K)" : "Play (K)"} disabled={!!trouble} onClick={player.toggle} />
        <Button size="small" type="text" icon={<ReloadOutlined aria-hidden />} aria-label="Forward 10 seconds" title="Forward 10 seconds (L)"
          disabled={!!trouble} onClick={() => player.skip(SKIP_S)}>10 s</Button>
        <Input size="small" className="media-time num" aria-label="Go to a time" title="Write a time, for example 5:24, then Enter"
          value={typed ?? shortClock(now)} status={wrong ? "error" : undefined} aria-invalid={wrong || undefined}
          onChange={(e) => { setTyped(e.target.value); setWrong(false); }} onFocus={(e) => e.target.select()} onBlur={leave}
          onPressEnter={go} onKeyDown={(e) => { if (e.key === "Escape") { leave(); e.currentTarget.select(); } }} />
        <span className="muted num">of {duration ? shortClock(duration) : "–"}</span>
        <PickMenu label="Speed" value={String(player.speed)} onChange={(v) => player.setSpeed(Number(v))}
          options={SPEEDS.map((n) => ({ value: String(n), label: `${n}×` }))} />
        <Popover trigger="click" placement="top" content={
          <div className="media-volume">
            <Slider min={0} max={100} step={5} value={player.volume} onChange={player.setVolume} ariaLabelForHandle="Sound level" />
            <span className="num">{player.volume}%</span>
          </div>
        }>
          <Button size="small" type="text" icon={player.volume ? <SoundOutlined /> : <MutedOutlined />}
            aria-label={`Sound level: ${player.volume}%`} title="Sound level" />
        </Popover>
        <MoreMenu label="More for this recording" items={[
          ...(video ? [{ key: "full", label: "Full screen", onSelect: fullScreen }] : []),
          ...more,
          { key: "keys", label: "Keyboard keys", onSelect: () => setKeysOpen(true) },
        ]} />
        {marking && (
          <span className="media-mark">
            <span className="muted">{marking.start === null ? "Mark a moment" : `From ${clock(marking.start)}`}</span>
            <Button size="small" onClick={marking.onStart}>Start at {shortClock(now)}</Button>
            <Button size="small" disabled={marking.start === null || now <= marking.start} title={`End at ${shortClock(now)}`}
              onClick={marking.onEnd}>End</Button>
          </span>
        )}
      </div>
      {wrong && <div className="media-wrong" role="alert">Write a time in this recording, for example 5:24.</div>}
      <Modal open={keysOpen} title="Keyboard keys" footer={null} width={420} onCancel={() => setKeysOpen(false)}>
        <MediaKeys />
      </Modal>
    </div>
  );
}

/** The keys that work while the player or its transcript has the keyboard. */
export function MediaKeys() {
  return (
    <dl className="media-keys">
      <dt>Play or pause</dt><dd><kbd>Space</kbd> <kbd>K</kbd></dd>
      <dt>10 seconds</dt><dd><kbd>J</kbd> back <kbd>L</kbd> forward</dd>
      <dt>Line by line</dt><dd><kbd>↑</kbd> <kbd>↓</kbd>, then <kbd>Enter</kbd></dd>
    </dl>
  );
}
