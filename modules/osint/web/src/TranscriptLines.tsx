import { useEffect, useRef, useState } from "react";
import { lineAt, lineRange, scrollFor } from "@caseorg/viewers/source/mediaKeys";
import { preciseTime, type Moment, type TranscriptPage, type TranscriptQuery } from "./transcriptData";

interface Props {
  data: TranscriptPage;
  options: TranscriptQuery;
  change: (options: TranscriptQuery) => void;
  position: number;
  selection?: Moment;
  cue: (moment: Moment) => void;
}

function highlighted(text: string, query: string) {
  if (!query) return text;
  const match = text.toLowerCase().indexOf(query.toLowerCase());
  if (match < 0) return text;
  return <>{text.slice(0, match)}<mark>{text.slice(match, match + query.length)}</mark>{text.slice(match + query.length)}</>;
}

export function TranscriptLines({ data, options, change, position, selection, cue }: Props) {
  const { lines, total, page, page_size: size } = data;
  const reading = data.selected!;
  const q = options.q ?? "";
  const list = useRef<HTMLOListElement>(null);
  const pivot = useRef<number | null>(null);
  const linked = lines.find(line => line.id === options.line);
  const opened = useRef<number | undefined>(undefined);
  const [follow, setFollow] = useState(!q && !options.page);
  const at = lineAt(lines, position);
  const current = at >= 0 && position < lines[at].end ? at : -1;
  const pages = Math.ceil(total / size);

  useEffect(() => {
    if (linked && linked.id !== opened.current) {
      opened.current = linked.id;
      cue(linked);
      return;
    }
    if (!follow || !lines.length) return;
    if ((page > 1 && position < lines[0].start) || (data.next_ms !== null && position >= data.next_ms)) {
      change({ reading, at: position });
    }
  }, [linked, cue, follow, lines, page, position, data.next_ms, change, reading]);

  useEffect(() => {
    const view = list.current;
    const row = view?.children[current] as HTMLElement | undefined;
    if (!view || !row || !follow) return;
    const offset = scrollFor({ top: row.offsetTop, height: row.offsetHeight },
      { top: view.scrollTop, height: view.clientHeight });
    if (offset !== null) view.scrollTop = offset;
  }, [current, follow]);

  return <>
    <form className="compact-actions transcript-find" role="search" aria-label="Search this transcript" onSubmit={event => {
      event.preventDefault();
      change({ reading, q: String(new FormData(event.currentTarget).get("speech") ?? "").trim() });
    }}>
      <input type="search" name="speech" aria-label="Find in transcript" defaultValue={q} placeholder="Find in transcript" maxLength={160} />
      <button type="submit" className="secondary">Find</button>
      {q && <button type="button" className="quiet" onClick={() => change({ reading })}>Clear search</button>}
      <span className="muted" role="status">{total.toLocaleString()} {q ? total === 1 ? "match" : "matches" : total === 1 ? "line" : "lines"}</span>
      {!q && total > 4 && <label className="check-line"><input type="checkbox" checked={follow}
        onChange={event => setFollow(event.target.checked)} />Follow playback</label>}
    </form>
    {lines.length > 0 && <ol className="spoken-lines" ref={list} aria-label="Transcript lines"
      onWheel={() => setFollow(false)} onTouchMove={() => setFollow(false)}>
      {lines.map((line, index) => {
        const selected = selection && line.start >= selection.start && line.end <= selection.end;
        return <li key={line.id}>
          <button type="button" aria-current={current === index ? "time" : undefined} aria-pressed={!!selected}
            onClick={event => {
              if (!event.shiftKey || pivot.current === null) pivot.current = index;
              cue(lineRange(lines, pivot.current, index));
            }}>
            <span className="spoken-time">{preciseTime(line.start)}</span>
            <span dir="auto">{line.speaker && <strong>{highlighted(line.speaker, q)} · </strong>}
              {line.correction && <>{highlighted(line.correction, q)}<br /><small>Machine text · </small></>}
              {highlighted(line.text, q)}</span>
          </button>
        </li>;
      })}
    </ol>}
    {pages > 1 && <div className="compact-actions">
      <button type="button" className="quiet" disabled={page <= 1}
        onClick={() => change({ reading, q, page: page - 1 })}>Previous lines</button>
      <span>Page {page} of {pages}</span>
      <button type="button" className="quiet" disabled={page >= pages}
        onClick={() => change({ reading, q, page: page + 1 })}>Next lines</button>
    </div>}
  </>;
}
