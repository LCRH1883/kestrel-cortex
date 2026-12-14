import { Alert, Button, Input, InputNumber, Select } from "antd";
import { useEffect, useId, useState } from "react";
import { utc } from "../format";
import { REVIEW_MARK, useReviewRow, type SavedRow } from "./savedApi";

/**
 * Your review of one row of a saved comparison: confirm what was found, reject it, or match the message by hand to
 * another message on the other side. Each review is added to the history below; none is changed.
 */
export function RowReview({ code, comparison, row }: { code: string; comparison: number; row: SavedRow }) {
  const fid = useId();
  const send = useReviewRow(code, comparison);
  const [note, setNote] = useState("");
  // The side the other message is on: the side this row has nothing on, or the one you choose.
  const sides = (["a", "b"] as const).filter((s) => row[s === "a" ? "b" : "a"] != null);
  const [side, setSide] = useState<"a" | "b">(row.b ? (row.a ? "b" : "a") : "b");
  const [seq, setSeq] = useState<number | null>(null);
  useEffect(() => {
    setNote("");
    setSeq(null);
    setSide(row.b ? (row.a ? "b" : "a") : "b");
    send.reset();
  }, [row.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const add = (decision: "confirmed" | "rejected" | "rematched") =>
    send.mutate(
      { row: row.id, decision, note, ...(decision === "rematched" ? { target_side: side, target_seq: seq! } : {}) },
      { onSuccess: () => (setNote(""), setSeq(null)) },
    );
  const now = row.review;
  return (
    <section className="cmp-side cmp-review" aria-label="Review">
      <h4 className="chat-prof-h">Review</h4>
      <p role="status">
        {now ? (
          <>
            <b>
              <span aria-hidden>{REVIEW_MARK[now.decision]}</span> {now.label}
            </b>
            {now.target && ` to ${now.target.side.toUpperCase()} message ${now.target.seq}`}
          </>
        ) : (
          <span className="muted">○ Not reviewed</span>
        )}
      </p>
      <label htmlFor={`${fid}-note`}>Note</label>
      <Input.TextArea
        id={`${fid}-note`}
        rows={2}
        maxLength={1000}
        value={note}
        onChange={(e) => setNote(e.target.value)}
      />
      <div className="cmp-buttons">
        <Button size="small" loading={send.isPending} onClick={() => add("confirmed")}>
          ✓ Confirm
        </Button>
        <Button size="small" loading={send.isPending} onClick={() => add("rejected")}>
          ✗ Reject
        </Button>
      </div>
      <label htmlFor={`${fid}-seq`}>Match by hand to message number</label>
      <div className="cmp-buttons">
        {sides.length > 1 && (
          <Select
            size="small"
            aria-label="Side of the other message"
            value={side}
            onChange={setSide}
            options={sides.map((s) => ({ value: s, label: `in ${s.toUpperCase()}` }))}
          />
        )}
        <InputNumber id={`${fid}-seq`} size="small" min={1} precision={0} value={seq} onChange={setSeq} />
        {sides.length === 1 && <span className="muted chat-small">in {sides[0].toUpperCase()}</span>}
        <Button size="small" disabled={seq == null} loading={send.isPending} onClick={() => add("rematched")}>
          ↔ Match by hand
        </Button>
      </div>
      {send.isError && <Alert type="error" showIcon title={send.error.message} />}
      <h4 className="chat-prof-h">History</h4>
      {row.reviews.length === 0 ? (
        <p className="muted chat-small">No reviews yet.</p>
      ) : (
        <ol className="cmp-history">
          {[...row.reviews].reverse().map((r) => (
            <li key={r.id}>
              <span aria-hidden>{REVIEW_MARK[r.decision]}</span> {r.label}
              {r.target && ` to ${r.target.side.toUpperCase()} message ${r.target.seq}`}
              <span className="muted chat-small">
                {" "}
                · {r.by || "unknown"} · {utc(r.at)}
              </span>
              {r.target?.text && <div className="muted chat-small">“{r.target.text}”</div>}
              {r.note && <div>{r.note}</div>}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
