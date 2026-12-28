import { EditOutlined, EyeOutlined } from "@caseorg/ui/icons";
import { motionReduced, useAppearance } from "@caseorg/ui/tokens/appearance";
import { Button } from "antd";
import { memo, useEffect, useMemo, useRef, useState } from "react";
import { groupMods, PassageMarker, type PassageGroup } from "../pdf/passageMarks";
import { WordEdit } from "./MediaTranscriptReview";
import { follows, lineAt, lineRange, scrollFor, shortClock } from "./mediaKeys";
import type { Moment } from "./Waveform";
import { spokenLines, wordAt, type SpokenLine, type TimedWord } from "./mediaWords";

type Span = [number, number];
const covers = (span: Span | null, w: { start: number; end: number }) => !!span && w.end > span[0] && w.start < span[1];

interface Props {
  words: TimedWord[];
  now: number;
  /** Passages linked to a claim, with their times. */
  moments: Moment[];
  /** An opened citation, and the moment being marked, in seconds. */
  cited: Span | null;
  marked: Span | null;
  editing: boolean;
  onEdit: (word: TimedWord, text: string) => void;
  /** Play from a time. */
  onPlay: (t: number) => void;
  /** Shift-click: mark from the first line to the second. */
  onMark: (range: { start: number; end: number }) => void;
  /** Counts up when the time was moved somewhere else (the strip, the time box): the lines follow again. */
  moved: number;
}

/**
 * The transcript's lines, keeping up with the sound until it is scrolled by hand. One Tab stop for the whole list: the
 * arrows go from line to line (MediaViewer), Enter plays the line. While words are corrected, the words of that line
 * are Tab stops too.
 */
export function MediaLines({ words, now, moments, cited, marked, editing, onEdit, onPlay, onMark, moved }: Props) {
  const lines = useMemo(() => spokenLines(words), [words]);
  // For each line the linked passages in it; a marker stands beside the line where a passage starts.
  const linked = useMemo(() => lines.map((l) => {
    const here = moments.filter((m) => m.end > l.start && m.start < l.end);
    return here.length ? here : null;
  }), [lines, moments]);
  const at = lineAt(lines, now);
  const word = wordAt(words, now);
  const [following, setFollowing] = useState(true);
  const [stop, setStop] = useState<number | null>(null);
  const [fixing, setFixing] = useState<number | null>(null);
  const pivot = useRef<number | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const still = motionReduced(useAppearance());
  const byHand = () => setFollowing((f) => follows(f, "scrolled"));

  useEffect(() => setFollowing((f) => follows(f, "moved")), [moved]);
  useEffect(() => setFixing(null), [editing]);
  useEffect(() => {
    const box = scroller.current;
    const line = box?.querySelector<HTMLElement>(`[data-line="${at}"]`);
    if (!box || !line || !following || fixing !== null) return;
    const top = scrollFor({ top: line.offsetTop, height: line.offsetHeight }, { top: box.scrollTop, height: box.clientHeight });
    if (top !== null) box.scrollTo({ top, behavior: still ? "auto" : "smooth" });
  }, [at, following, still, fixing]);

  // One object that never changes, so a line is drawn again only when something about that line changed.
  const act = useRef({} as LineActions);
  act.current = {
    line: (i, shift) => {
      if (shift) {
        onMark(lineRange(lines, pivot.current ?? Math.max(at, 0), i));
        return;
      }
      pivot.current = i;
      setFollowing((f) => follows(f, "moved"));
      onPlay(lines[i].start);
    },
    word: (n, line) => {
      if (editing) return setFixing(n);
      if (!window.getSelection()?.isCollapsed) return; // words were being selected to copy
      pivot.current = line;
      setFollowing((f) => follows(f, "moved"));
      onPlay(words[n].start);
    },
    focus: setStop,
    save: (n, text) => {
      onEdit(words[n], text);
      setFixing(null);
    },
    cancel: () => setFixing(null),
  };
  const tabStop = Math.min(stop ?? Math.max(at, 0), lines.length - 1);

  return (
    <div className="media-lines">
      {!following && (
        <Button size="small" className="media-follow" icon={<EyeOutlined aria-hidden />} onClick={() => setFollowing((f) => follows(f, "asked"))}>
          Follow the sound
        </Button>
      )}
      <div ref={scroller} className={`media-lines__scroll${editing ? " media-viewer__words--editing" : ""}`} role="group" aria-label="Transcript lines"
        onWheel={byHand} onTouchMove={byHand}
        onPointerDown={(e) => { if (e.target === e.currentTarget) byHand(); /* the scroll bar */ }}
        onKeyDown={(e) => { if (["PageUp", "PageDown", "Home", "End", "ArrowUp", "ArrowDown"].includes(e.key)) byHand(); }}>
        {lines.map((l, i) => (
          <Line key={l.from} act={act} line={l} index={i} words={words} isNow={i === at} tabStop={i === tabStop} editing={editing}
            word={word >= l.from && word < l.to ? word : -1} fixing={fixing !== null && fixing >= l.from && fixing < l.to ? fixing : -1}
            linked={linked[i]} before={i ? lines[i - 1].end : -1} cited={covers(cited, l) ? cited : null} marked={covers(marked, l) ? marked : null} />
        ))}
      </div>
    </div>
  );
}

interface LineActions {
  line: (index: number, shift: boolean) => void;
  word: (n: number, line: number) => void;
  focus: (index: number) => void;
  save: (n: number, text: string) => void;
  cancel: () => void;
}

interface LineProps {
  act: { current: LineActions };
  line: SpokenLine;
  index: number;
  words: TimedWord[];
  isNow: boolean;
  tabStop: boolean;
  editing: boolean;
  /** The word being spoken and the word being corrected, when they are in this line; else -1. */
  word: number;
  fixing: number;
  linked: Moment[] | null;
  /** When the line before ended. */
  before: number;
  cited: Span | null;
  marked: Span | null;
}

const Line = memo(function Line({ act, line, index, words, isNow, tabStop, editing, word, fixing, linked, before, cited, marked }: LineProps) {
  const time = shortClock(line.start);
  const starts: PassageGroup[] = (linked ?? []).filter((m) => m.start >= before || before < 0).map((m) => m.group);
  return (
    <div data-line={index} className={`media-line${isNow ? " is-now" : ""}`} aria-current={isNow ? "time" : undefined}>
      {starts.length ? <PassageMarker groups={starts} className="media-line__mark" /> : <span />}
      <button type="button" className="media-line__time" data-line-time={index} tabIndex={tabStop ? 0 : -1}
        aria-label={`Play from ${time}`} title={`Play from ${time}. Shift-click another line to mark from one to the other.`}
        onFocus={() => act.current.focus(index)} onClick={(e) => act.current.line(index, e.shiftKey)}>{time}</button>
      <span>
        {words.slice(line.from, line.to).map((w, k) => {
          const n = line.from + k;
          const passage = linked?.find((m) => covers([m.start, m.end], w))?.group;
          const cls = ["media-word", ...(passage ? groupMods(passage).map((m) => `src-hl--${m}`) : []), n === word ? "media-word--now" : "", covers(cited, w) ? "media-word--cited" : "",
            covers(marked, w) ? "media-word--marked" : "", w.heard !== undefined ? "media-word--edited" : ""].filter(Boolean).join(" ");
          const heard = w.heard !== undefined ? `corrected by hand, heard “${w.heard}”` : "";
          const said = <>{w.text}{w.heard !== undefined && <EditOutlined className="media-word__mark" aria-label="corrected" />}</>;
          return (
            <span key={n}>
              {k > 0 && " "}
              {n === fixing ? <WordEdit word={w} onCancel={() => act.current.cancel()} onSave={(text) => act.current.save(n, text)} />
                : editing ? (
                  <button type="button" className={cls} tabIndex={tabStop ? 0 : -1} title={`Correct this word${heard && ` · ${heard}`}`}
                    onClick={() => act.current.word(n, index)}>{said}</button>
                ) : <span className={cls} title={heard || undefined} onClick={() => act.current.word(n, index)}>{said}</span>}
            </span>
          );
        })}
      </span>
    </div>
  );
});
