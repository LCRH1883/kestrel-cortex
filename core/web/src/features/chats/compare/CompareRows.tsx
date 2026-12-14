import { useEffect, useRef, useState } from "react";
import { Button } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl } from "@caseorg/ui/links/urls";
import type { CompareMessage, CompareResult, CompareRow, CompareStatus } from "./compareApi";
import { REVIEW_MARK } from "./savedApi";

/** A shape for every status, always next to its word, so the lane reads without colour. */
export const MARK: Record<CompareStatus, string> = {
  media_differs: "≠",
  media_unavailable: "?",
  identical: "=",
  text_differs: "≈",
  time_differs: "⏱",
  sender_differs: "👤",
  order_differs: "↕",
  only_a: "◀",
  only_b: "▶",
  outside_coverage: "…",
  uncertain: "?",
};
const PAGE = 1000;

/** Rows: A on the left, the status lane in the middle, B on the right. */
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
        <span>A · {a}</span>
        <span>Status</span>
        <span>B · {b}</span>
      </div>
      {rows.slice(0, limit).map((r, n) => (
        <div
          key={n}
          role="listitem"
          tabIndex={0}
          data-row={n}
          className={`cmp-row is-${r.status}${n === selected ? " is-selected" : ""}`}
          aria-current={n === selected}
          onClick={() => onSelect(n)}
          onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelect(n)}
        >
          <Cell m={r.a} />
          <span className="cmp-status">
            <span aria-hidden>{MARK[r.status]}</span> {r.label}
            {r.review && (
              <span className="cmp-review-state">
                <span aria-hidden>{REVIEW_MARK[r.review.decision]}</span> {r.review.label}
              </span>
            )}
          </span>
          <Cell m={r.b} />
        </div>
      ))}
      {rows.length > limit && (
        <Button className="cmp-more" onClick={() => setLimit((x) => x + PAGE)}>
          Show {Math.min(PAGE, rows.length - limit)} more of {rows.length - limit}
        </Button>
      )}
    </div>
  );
}

function Cell({ m }: { m: CompareMessage | null }) {
  if (!m) return <span className="cmp-cell is-empty">—</span>;
  if (m.missing) return <span className="cmp-cell is-empty">#{m.seq} · no longer in the reading that was compared</span>;
  return (
    <span className="cmp-cell">
      <span className="cmp-meta">
        #{m.seq} · {m.local ? m.local.replace("T", " ") : "no time"} · {m.sender || "(system)"}
      </span>
      <span className="cmp-text">{m.text || <i>no text</i>}</span>
    </span>
  );
}

/** The selected row: both messages in full, where they are in the originals, and the word difference. */
export function RowDetail({ code, d, row }: { code: string; d: CompareResult; row: CompareRow }) {
  return (
    <div className="cmp-detail">
      <p>
        <b>
          {MARK[row.status]} {row.label}
        </b>
        {row.time_delta != null && ` · ${row.time_delta} s apart after the offset`}
        {row.similarity != null && row.status !== "identical" && ` · text similarity ${Math.round(row.similarity * 100)}%`}
        {row.media && ` · [media] ${row.media.text}`}
      </p>
      {row.diff && (
        <p className="cmp-diff" aria-label="Word difference">
          {row.diff.map(([op, text], i) =>
            op === "equal" ? (
              <span key={i}>{text} </span>
            ) : op === "delete" ? (
              <del key={i} title="Only in A">
                {text}{" "}
              </del>
            ) : (
              <ins key={i} title="Only in B">
                {text}{" "}
              </ins>
            ),
          )}
        </p>
      )}
      <Side code={code} side="A" chat={d.a} m={row.a} />
      <Side code={code} side="B" chat={d.b} m={row.b} />
    </div>
  );
}

function Side({ code, side, chat, m }: {
  code: string;
  side: string;
  chat: CompareResult["a"];
  m: CompareMessage | null;
}) {
  return (
    <section className="cmp-side" aria-label={`Side ${side}`}>
      <h4 className="chat-prof-h">
        {side} · {chat.label}
      </h4>
      {m?.missing ? (
        <p className="muted">
          Message {m.seq} ({m.sha256.slice(0, 16)}…) is no longer in the reading that was compared.
        </p>
      ) : m ? (
        <>
          <p className="cmp-text">{m.text}</p>
          <p className="muted chat-small">
            Message {m.seq} · {m.sender || "(system)"} · {m.local.replace("T", " ") || "no time"} · lines {m.lines[0]}
            {m.lines[1] !== m.lines[0] ? `–${m.lines[1]}` : ""} of the original
          </p>
          <p className="muted chat-small mono" title="sha256 of the message's original bytes">
            {m.sha256.slice(0, 16)}…
          </p>
          <RefLink to={chatUrl(code, chat.label, { v: chat.version, msg: m.seq, gen: chat.generation })}>
            Open in {chat.label}
          </RefLink>
        </>
      ) : (
        <p className="muted">Not in this copy.</p>
      )}
    </section>
  );
}
