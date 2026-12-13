import { Alert, Spin } from "antd";
import { DATE_ORDER_OPTIONS, KindMarkers, localFull, plural } from "../format";
import type { PreviewResult } from "../types";

const pct = (n: number) => `${(n * 100).toFixed(n === 1 || n === 0 ? 0 : 1)}%`;

/**
 * What the rules being edited make of this chat: the checks first (coverage, count, time order, senders),
 * then the lines nothing explains, then the first messages. State is in words, never colour alone.
 */
export function ProfileReport({
  result,
  pending,
  error,
}: {
  result?: PreviewResult;
  pending: boolean;
  error?: string;
}) {
  if (error) return <Alert type="error" showIcon title={error} />;
  if (!result) return pending ? <Spin /> : null;
  const r = result.report;
  const senders = Object.entries(result.senders).sort((a, b) => b[1] - a[1]);
  const countOff = r && r.stated != null && r.stated !== r.found;
  return (
    <div className={`chat-prof-report${pending ? " is-stale" : ""}`} aria-busy={pending}>
      {r && (
        <dl className="chat-prof-checks" aria-label="Checks">
          <dt>Lines explained</dt>
          <dd>
            <Mark ok={r.unrecognised === 0} /> {pct(r.coverage)}
            {r.unrecognised > 0 && <span className="muted"> · {plural(r.unrecognised, "line")} not recognised</span>}
          </dd>
          <dt>Messages</dt>
          <dd>
            <Mark ok={r.found > 0 && !countOff} /> {r.found.toLocaleString()} found
            {r.stated != null && (
              <span className={countOff ? undefined : "muted"}>
                {" "}
                · the file says {r.stated.toLocaleString()}
                {countOff ? " (they differ)" : " (they match)"}
              </span>
            )}
          </dd>
          <dt>From – to</dt>
          <dd>
            {r.first_local ? (
              <span className="num">
                {localFull(r.first_local)} – {localFull(r.last_local)}
              </span>
            ) : (
              <span className="muted">no readable times</span>
            )}
          </dd>
          <dt>Time order</dt>
          <dd>
            <Mark ok={r.backwards === 0} />{" "}
            {r.backwards === 0
              ? "always forward"
              : `goes backwards ${plural(r.backwards, "time")} (at message ${r.backwards_seqs.slice(0, 5).join(", ")}${r.backwards > 5 ? " …" : ""})`}
          </dd>
          {result.date_order && (
            <>
              <dt>Date order</dt>
              <dd>
                {DATE_ORDER_OPTIONS.find((o) => o.value === result.date_order)?.label ?? result.date_order}
                {result.date_ambiguous && <span> (can't be told apart; check it)</span>}
              </dd>
            </>
          )}
          <dt>Senders</dt>
          <dd>
            {senders.length ? senders.map(([n, c]) => `${n} (${c})`).join(", ") : <span className="muted">none</span>}
          </dd>
        </dl>
      )}
      {r && !r.whole_file && (
        <p className="muted chat-small">The file is large: these checks cover the first messages only.</p>
      )}

      {r && r.unrecognised_lines.length > 0 && (
        <>
          <h4 className="chat-prof-h">Lines not recognised</h4>
          <ol className="chat-prof-lines" aria-label="Lines not recognised">
            {r.unrecognised_lines.map((l) => (
              <li key={l.no}>
                <span className="num muted">{l.no}</span>
                <code>{l.text || " "}</code>
              </li>
            ))}
          </ol>
        </>
      )}

      <h4 className="chat-prof-h">First messages</h4>
      {result.messages.length === 0 ? (
        <p className="muted">No messages found with these rules.</p>
      ) : (
        <ol className="chat-preview">
          {result.messages.slice(0, 25).map((m) => (
            <li key={m.seq} className={r?.backwards_seqs.includes(m.seq) ? "is-backwards" : undefined}>
              <div className="chat-preview-head">
                <span className="num">{localFull(m.sent_local) ?? <span className="muted">{m.sent_raw}</span>}</span>
                <b>{m.sender || "—"}</b>
                <span className="muted">
                  line {m.lines[0]}
                  {r?.backwards_seqs.includes(m.seq) && " · earlier than the message above"}
                </span>
              </div>
              {m.body && <div className="chat-text">{m.body}</div>}
              <KindMarkers m={{ kind: m.kind, media: [], edited: false }} />
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

function Mark({ ok }: { ok: boolean }) {
  return <span className={`dot ${ok ? "m-ok" : "m-warn"}`} role="img" aria-label={ok ? "Fine" : "Check this"} />;
}
