import { useQuery } from "@tanstack/react-query";
import { CloseOutlined, LeftOutlined, RightOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { App as AntApp, Button, Input } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { excerptsApi, linksKey, transcriptsApi, type TranscriptDetail } from "./api";
import { LineActions } from "./LineActions";
import {
  barsByLine, compare, find, indexOf, parseRange, rangeLabel, selection, speakerCounts, speakerWord, turnSpeakers,
} from "./transcriptView";

/**
 * The transcript, one printed page at a time. The gutter
 * shows the line number (click to start a selection, Shift-click to extend it) and the excerpt bars: solid for
 * ours, hatched for theirs, each also named in the Excerpts panel.
 */
export function TranscriptReader({ code, transcript, at, onAt }: {
  code: string; transcript: TranscriptDetail; at: string; onAt: (range: string) => void;
}) {
  const { message } = AntApp.useApp();
  const lines = transcript.lines;
  const pages = useMemo(() => [...new Set(lines.map((l) => l[0]))], [lines]);
  const speakers = useMemo(() => turnSpeakers(lines), [lines]);
  const speakerList = useMemo(() => speakerCounts(lines), [lines]);
  const target = parseRange(at);
  const [page, setPage] = useState<number>(target?.[0][0] ?? pages[0]);
  // What is being typed in the page box; null shows where the reader is.
  const [goTo, setGoTo] = useState<string | null>(null);
  const [who, setWho] = useState("");
  const [finding, setFinding] = useState(false);
  const paper = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState("");
  const [hit, setHit] = useState(0);
  const [pick, setPick] = useState<[number, number] | null>(null);

  const excerpts = useQuery({ queryKey: ["excerpts", code, transcript.id], queryFn: () => excerptsApi.list(code, transcript.id) });
  const cites = useQuery({ queryKey: ["transcript-cites", code, transcript.id], queryFn: () => transcriptsApi.cites(code, transcript.id) });
  const links = useQuery({ queryKey: linksKey(code, transcript.id), queryFn: () => excerptsApi.links(code, transcript.id) });
  const bars = useMemo(() => barsByLine(lines, excerpts.data ?? []), [lines, excerpts.data]);
  const cited = useMemo(() => barsByLine(lines, [...(cites.data ?? []), ...(links.data ?? [])]
    .map((c, i) => ({ id: i, from: c.from, to: c.to, side: "ours" as const }))), [lines, cites.data, links.data]);
  const hits = useMemo(() => find(lines, query), [lines, query]);

  useEffect(() => {
    if (target && pages.includes(target[0][0])) setPage(target[0][0]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [at]);
  useEffect(() => {
    const r = parseRange(at);
    if (!r) return;
    document.getElementById(`tr-l-${indexOf(lines, r[0])}`)?.scrollIntoView({ block: "center" });
  }, [page, at, lines]);

  const first = indexOf(lines, [page, 0]);
  const shown: number[] = [];
  for (let i = Math.max(first, 0); i < lines.length && lines[i][0] === page; i++) shown.push(i);
  const pageAt = pages.indexOf(page);
  const sel = pick ? selection(lines, pick[0], pick[1]) : null;
  const inTarget = (i: number) => !pick && target !== null && compare([lines[i][0], lines[i][1]], target[0]) >= 0
    && compare([lines[i][0], lines[i][1]], target[1]) <= 0;
  const inSel = (i: number) => pick !== null && i >= Math.min(...pick) && i <= Math.max(...pick);

  const jump = (value: string) => {
    if (value.trim() === here) return setGoTo(null);
    if (pages.includes(Number(value))) {
      setPage(Number(value));
      return setGoTo(null);
    }
    const r = parseRange(value);
    if (!r) {
      message.warning("Write page:line, for example 45:12 or 45:12–46:3.");
      return;
    }
    if (indexOf(lines, r[0]) < 0 || !pages.includes(r[0][0])) {
      message.warning(`${rangeLabel(r[0], r[0])} is not in this transcript.`);
      return;
    }
    setGoTo(null);
    onAt(rangeLabel(r[0], r[1]));
  };
  const findNext = (step: number) => {
    if (!hits.length) return;
    const n = (hit + step + hits.length) % hits.length;
    setHit(n);
    const [p, l] = lines[hits[n]];
    onAt(`${p}:${l}`);
  };
  const clickLine = (i: number, extend: boolean) => setPick(extend && pick ? [pick[0], i] : [i, i]);
  const wording = sel ? lines.slice(Math.min(...pick!), Math.max(...pick!) + 1).map((l) => l[3]).join("\n") : "";

  const here = target && target[0][0] === page ? rangeLabel(target[0], target[0]) : String(page);
  const turn = (step: number) => {
    setPage(pages[pageAt + step]);
    setGoTo(null);
    paper.current?.scrollTo({ top: 0 });
  };

  return (
    <div className="tr-reader">
      <div className="tr-bar" role="toolbar" aria-label="Transcript tools">
        <Button type="text" size="small" icon={<LeftOutlined />} aria-label="Previous page" title="Previous page"
          disabled={pageAt <= 0} onClick={() => turn(-1)} />
        <Input className="tr-goto num" size="small" aria-label="Go to page and line" title="Page and line, for example 45:12"
          value={goTo ?? here} onChange={(e) => setGoTo(e.target.value)} onFocus={(e) => e.target.select()}
          onBlur={() => setGoTo(null)} onPressEnter={(e) => jump(e.currentTarget.value)} />
        <span className="muted num">of {transcript.first_page}–{transcript.last_page}</span>
        <Button type="text" size="small" icon={<RightOutlined />} aria-label="Next page" title="Next page"
          disabled={pageAt >= pages.length - 1} onClick={() => turn(1)} />
        <span className="tr-gap" />
        <PickMenu label="Speaker" hideLabel value={who} onChange={setWho}
          options={[{ value: "", label: "All speakers" },
            ...speakerList.map((s) => ({ value: s.speaker, label: `${speakerWord(s.speaker)} · ${s.count}` }))]} />
        {finding ? (
          <span className="tr-find" role="search">
            <Input size="small" allowClear autoFocus placeholder="Find" aria-label="Find in transcript"
              value={query} onChange={(e) => { setQuery(e.target.value); setHit(0); }} onPressEnter={(e) => findNext(e.shiftKey ? -1 : 1)}
              onKeyDown={(e) => { if (e.key === "Escape") { setQuery(""); setFinding(false); } }} />
            {query && <span className="muted num" role="status">{hits.length ? `${hit + 1} of ${hits.length}` : "No matches"}</span>}
            {hits.length > 1 && <Button size="small" onClick={() => findNext(1)}>Next</Button>}
            <Button type="text" size="small" icon={<CloseOutlined />} aria-label="Close find" onClick={() => { setQuery(""); setFinding(false); }} />
          </span>
        ) : <Button type="text" size="small" icon={<SearchOutlined aria-hidden />} onClick={() => setFinding(true)}>Find</Button>}
      </div>
      <div className="tr-ground" ref={paper}>
      <div className="tr-page" aria-label={`Page ${page}`}>
        <div className="tr-pagehead">Page {page}</div>
        {shown.map((i) => {
          const [p, l, marker, text] = lines[i];
          const lineBars = bars.get(i) ?? [];
          const muted = (who && speakers[i] !== who) || (query && !hits.includes(i));
          const cls = ["tr-ln", muted ? "muted" : "", inTarget(i) ? "target" : "", inSel(i) ? "sel" : "",
            hits[hit] === i && query ? "hit" : ""].filter(Boolean).join(" ");
          return (
            <div key={i} id={`tr-l-${i}`} className={cls}>
              <button type="button" className="tr-no" aria-label={`Line ${p}:${l}`}
                onClick={(e) => clickLine(i, e.shiftKey)}>{l}</button>
              <span className="tr-mb" aria-hidden="true">
                {lineBars.filter((b) => b.side === "ours").length > 0 && <i className="tr-ours" />}
                {lineBars.filter((b) => b.side === "theirs").length > 0 && <i className="tr-theirs" />}
              </span>
              <span className={`tr-text${cited.has(i) ? " cited" : ""}`}>
                {marker && text.startsWith(marker) ? <><b>{marker}</b>{text.slice(marker.length)}</> : text}
              </span>
            </div>
          );
        })}
      </div>
      <div className="tr-key muted">
        <span><i className="tr-ours" /> Ours (solid)</span>
        <span><i className="tr-theirs" /> Theirs (hatched, read-only)</span>
        <span><span className="cited">Underlined</span> lines are cited by an event or linked to a claim</span>
      </div>
      {sel && <LineActions code={code} transcript={transcript} from={sel[0]} to={sel[1]} wording={wording}
        onClear={() => setPick(null)} />}
      </div>
    </div>
  );
}
