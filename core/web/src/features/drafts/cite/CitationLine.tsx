import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { firstToFix, lineParts, lineSentence, WITHHELD } from "./citationWords";
import { StateMark } from "./StateMark";
import type { Citations } from "./useCitations";
import "./citations.css";

/** One line under a draft: how many places name a source, and what the app found there. Each part opens the panel. */
export function CitationLine({ citations }: { citations: Citations }) {
  const { check, loading, stale, failed, retry, show } = citations;
  const said = useSaid(check && !stale ? lineSentence(check) : null);
  const line = check && lineParts(check);
  const first = check && firstToFix(check);
  const { room, full, fits } = useFits(line);
  return (
    <div className="cite-room" ref={room}>
      <span className="sr-only" role="status">{said}</span>
      {failed ? (
        <div className="cite-line" role="alert">
          <span className="cite-line-note">Could not check the citations.</span>
          <button type="button" className="cite-part cite-part--link" onClick={retry}>Try again</button>
        </div>
      ) : loading ? (
        <div className="cite-line"><span className="cite-line-note">Checking citations…</span></div>
      ) : check?.state === "withheld" ? (
        <div className="cite-line"><span className="cite-line-note">{WITHHELD}</span></div>
      ) : line ? (
        <div className={`cite-line${stale ? " is-stale" : ""}${fits ? "" : " is-short"}`} role="group" aria-label="Citations in this draft">
          <span className="cite-line-full" ref={full} aria-hidden={!fits || undefined}>
            <span className="cite-total">{line.total}</span>
            {line.parts.map((p) => (
              <button key={p.state} type="button" className="cite-part" onClick={() => show(p.state)}>
                <StateMark state={p.state} silent />
                {p.text}
              </button>
            ))}
          </span>
          <span className="cite-line-short">
            <button type="button" className="cite-part" onClick={() => show(first ?? "checked")}>
              <StateMark state={first ?? "checked"} silent />{line.short}
            </button>
          </span>
          {check?.truncated && <span className="cite-line-note" title="The draft or its sources are too long for one check. The counts cover the part that was read.">Not all compared</span>}
          {stale && <span className="cite-line-note cite-line-when">at the last save</span>}
        </div>
      ) : null}
    </div>
  );
}

/** Whether the whole line has room. It stays in place unseen when it has not, so that it can be measured again. */
function useFits(line: unknown) {
  const room = useRef<HTMLDivElement>(null);
  const full = useRef<HTMLSpanElement>(null);
  const [fits, setFits] = useState(true);
  useLayoutEffect(() => {
    if (!room.current) return;
    const measure = () => {
      if (room.current && full.current) setFits(full.current.scrollWidth + 10 <= room.current.clientWidth);
    };
    measure();
    const seen = new ResizeObserver(measure);
    seen.observe(room.current);
    return () => seen.disconnect();
  }, [line]);
  return { room, full, fits };
}

/** Words for a screen reader when the numbers change after a save; nothing when the draft is first opened. */
function useSaid(sentence: string | null): string {
  const before = useRef<string | null>(null);
  const [said, setSaid] = useState("");
  useEffect(() => {
    if (sentence === null) return;
    if (before.current !== null && before.current !== sentence) setSaid(sentence || "No citations");
    before.current = sentence;
  }, [sentence]);
  return said;
}
