import { useEffect, useRef, useState } from "react";
import { Button } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { dayLabel, localDay, localMinute, localTime } from "../format";
import type { CompareMessage, CompareResult, CompareRow } from "./compareApi";
import { CompareMark, ReviewMark } from "./marks";

const PAGE = 1000;
type Diff = CompareRow["diff"];

const rowDay = (r: CompareRow) => localDay(r.a?.local || r.b?.local || null);

/** One row per message: the result, your export (A), their copy (B), under the day it was sent. */
export function CompareRows({ rows, selected, onSelect, a, b }: {
  rows: CompareRow[];
  selected?: number;
  onSelect: (n: number) => void;
  a: string;
  b: string;
}) {
  const [limit, setLimit] = useState(PAGE);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => setLimit(PAGE), [rows]);
  useEffect(() => {
    if (selected == null) return;
    if (selected >= limit) setLimit(selected + PAGE);
    ref.current?.querySelector<HTMLElement>(`[data-row="${selected}"]`)?.scrollIntoView({ block: "nearest" });
  }, [selected, limit]);
  return (
    <div className="cmp-rows" ref={ref} role="list" aria-label={`Comparison of ${a} and ${b}`}>
      <div className="cmp-head" aria-hidden>
        <span>Result</span>
        <span>A: your export</span>
        <span>B: their copy</span>
      </div>
      {rows.slice(0, limit).map((r, n) => {
        const day = rowDay(r);
        return <div key={n} role="presentation">
          {day && (n === 0 || rowDay(rows[n - 1]) !== day) && <div className="cmp-day" role="presentation">{dayLabel(day)}</div>}
          <div
            role="listitem"
            tabIndex={0}
            data-row={n}
            className={`cmp-row is-${r.status}${n === selected ? " is-selected" : ""}`}
            aria-current={n === selected}
            onClick={() => onSelect(n)}
            onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onSelect(n))}
          >
            <span className="cmp-status">
              <CompareMark status={r.status} label={r.label} />
              {r.review && <ReviewMark decision={r.review.decision} label={r.review.label} />}
            </span>
            <Cell m={r.a} diff={r.diff} side="delete" />
            <Cell m={r.b} diff={r.diff} side="insert" />
          </div>
        </div>;
      })}
      {rows.length > limit && (
        <Button className="cmp-more" onClick={() => setLimit((x) => x + PAGE)}>
          Show {Math.min(PAGE, rows.length - limit)} more of {rows.length - limit}
        </Button>
      )}
    </div>
  );
}

const time = (m: CompareMessage) => localTime({ sent_local: m.local || null, precision: "minute" }) ?? "no time";

function Cell({ m, diff, side }: { m: CompareMessage | null; diff?: Diff; side: "delete" | "insert" }) {
  if (!m) return <span className="cmp-cell is-empty">Not in this copy</span>;
  if (m.missing) return <span className="cmp-cell is-empty">{m.seq} · no longer in the reading that was compared</span>;
  return (
    <span className="cmp-cell">
      <span className="cmp-meta num">{m.seq} · {m.sender || "(system)"} · {time(m)}</span>
      <span className="cmp-text cmp-diff">
        {diff ? <Words diff={diff.filter(([op]) => op === "equal" || op === side)} /> : m.text || <i>no text</i>}
      </span>
    </span>
  );
}

function Words({ diff }: { diff: NonNullable<Diff> }) {
  return <>{diff.map(([op, text], i) =>
    op === "equal" ? <span key={i}>{text} </span>
      : op === "delete" ? <span key={i}><del title="Only in A">{text}</del>{" "}</span>
        : <span key={i}><ins title="Only in B">{text}</ins>{" "}</span>)}</>;
}

/** The selected row: the words that changed, both messages in full, and where they are in the originals. */
export function RowDetail({ code, d, row, position }: { code: string; d: CompareResult; row: CompareRow; position: string }) {
  const more = [
    row.time_delta != null && `${row.time_delta} s apart after the offset`,
    row.similarity != null && row.status !== "identical" && `text similarity ${Math.round(row.similarity * 100)}%`,
    row.media && `[media] ${row.media.text}`,
  ].filter(Boolean);
  return (
    <>
      <div className="cmp-detail-head">
        <CompareMark status={row.status} label={row.label} />
        <span className="muted chat-small num">{position}</span>
        {more.length > 0 && <p className="muted chat-small">{more.join(" · ")}</p>}
      </div>
      {row.diff && (
        <PanelSection title="Words that changed">
          <p className="cmp-diff" aria-label="Word difference"><Words diff={row.diff} /></p>
          <p className="cmp-diff muted chat-small"><del>Crossed out</del> only in A &nbsp; <ins>Underlined</ins> only in B</p>
        </PanelSection>
      )}
      <Side code={code} title="A: your export" chat={d.a} m={row.a} />
      <Side code={code} title="B: their copy" chat={d.b} m={row.b} />
    </>
  );
}

function Side({ code, title, chat, m }: {
  code: string;
  title: string;
  chat: CompareResult["a"];
  m: CompareMessage | null;
}) {
  return (
    <PanelSection title={title} extra={m && !m.missing &&
      <RefLink to={chatUrl(code, chat.label, { v: chat.version, msg: m.seq, gen: chat.generation })} title={`Open in ${chat.label}`}>Open</RefLink>}>
      {m?.missing ? (
        <p className="muted">
          Message {m.seq} ({m.sha256.slice(0, 16)}…) is no longer in the reading that was compared.
        </p>
      ) : m ? (
        <>
          <p className="cmp-text">{m.text}</p>
          <PropertyList labelWidth={96}>
            <Prop label="Message">{m.seq}, {m.sender || "(system)"}</Prop>
            <Prop label="Phone time">{localMinute(m.local || null) ?? "no time"}</Prop>
            <Prop label="Lines">{m.lines[0]}{m.lines[1] !== m.lines[0] ? `–${m.lines[1]}` : ""} of the original</Prop>
            <Prop label="sha256"><span className="mono" title="sha256 of the message's original bytes">{m.sha256.slice(0, 16)}…</span></Prop>
          </PropertyList>
        </>
      ) : (
        <p className="muted">Not in this copy.</p>
      )}
    </PanelSection>
  );
}
