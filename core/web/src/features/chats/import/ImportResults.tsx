import type { ReactNode } from "react";
import type { ChatImportResult, ChatImportStatus, ChatPreview, ChatProfileSummary, PreviewMessage } from "./types";

const PREVIEW_ROWS = 10;
const BODY_CHARS = 140;

export const DATE_ORDER_LABELS: Record<string, string> = {
  "": "Detect",
  ymd: "Year-month-day (Y-M-D)",
  dmy: "Day-month-year (D-M-Y)",
  mdy: "Month-day-year (M-D-Y)",
};

const STATUS: Record<ChatImportStatus, { mark: string; word: string }> = {
  imported: { mark: "ok", word: "Imported" },
  replayed: { mark: "m-ring", word: "Already imported" },
  error: { mark: "error", word: "Failed" },
};

/** A shaped mark plus a visible word: state is never shown by colour alone. */
function State({ mark, children }: { mark: string; children: ReactNode }) {
  return (
    <span className="chat-imp-state">
      <span className={`dot ${mark}`} aria-hidden />
      {children}
    </span>
  );
}

const KIND_LABELS: Record<string, string> = {
  media: "Attachment",
  media_missing: "Media not included",
  system: "System",
  deleted: "Deleted",
  call: "Call",
  location: "Location",
  poll: "Poll",
  contact: "Contact card",
};

function shortBody(m: PreviewMessage): string {
  const text = m.body.replace(/\s+/g, " ").trim();
  const body = text.length > BODY_CHARS ? `${text.slice(0, BODY_CHARS - 1)}…` : text;
  const kind = m.kind && m.kind !== "text" ? KIND_LABELS[m.kind] ?? m.kind : "";
  if (kind) return body ? `[${kind}] ${body}` : `[${kind}]`;
  return body;
}

function Senders({ senders }: { senders: Record<string, number> }) {
  const rows = Object.entries(senders).sort((a, b) => b[1] - a[1]);
  if (!rows.length) return <span className="chat-imp-muted">None found in the preview</span>;
  return (
    <span>
      {rows.map(([name, count], i) => (
        <span key={name}>
          {i > 0 && " · "}
          {name} <span className="chat-imp-num">({count})</span>
        </span>
      ))}
    </span>
  );
}

function PreviewFacts({ preview, profiles }: { preview: ChatPreview; profiles: ChatProfileSummary[] }) {
  const profile = profiles.find((p) => p.key === preview.profile_key);
  return (
    <>
      <dt>Format</dt>
      <dd>{profile?.label ?? (preview.profile_key || "Not recognised")}</dd>
      <dt>Date order</dt>
      <dd>
        {DATE_ORDER_LABELS[preview.date_order] ?? (preview.date_order || "Not decided")}
        {preview.date_ambiguous && (
          <div>
            <State mark="warn">Ambiguous, please confirm</State>
            {preview.date_reason && <span className="chat-imp-muted"> {preview.date_reason}.</span>}
            <span className="chat-imp-muted"> You can change it in the chat's settings after opening it.</span>
          </div>
        )}
        {!preview.date_ambiguous && preview.date_reason && (
          <span className="chat-imp-muted"> · {preview.date_reason}</span>
        )}
      </dd>
      <dt>Encoding</dt>
      <dd>{preview.encoding || "Unknown"}</dd>
      <dt>Senders found</dt>
      <dd>
        <Senders senders={preview.senders} />
        <div className="chat-imp-muted">Counted in the preview only. Set who the owner is after import.</div>
      </dd>
      <dt>Warnings</dt>
      <dd>
        {preview.warnings.length === 0 ? (
          <State mark="ok">None</State>
        ) : (
          <ul className="chat-imp-warnings">
            {preview.warnings.map((w, i) => (
              <li key={`${w.code}-${i}`}>
                <State mark="warn">{w.message}</State>
              </li>
            ))}
          </ul>
        )}
      </dd>
    </>
  );
}

function PreviewTable({ messages }: { messages: PreviewMessage[] }) {
  const rows = messages.slice(0, PREVIEW_ROWS);
  if (!rows.length) return <div className="chat-imp-muted">No messages were recognised in the preview.</div>;
  return (
    <table className="chat-imp-table">
      <caption>
        First {rows.length} message{rows.length === 1 ? "" : "s"} as understood
      </caption>
      <thead>
        <tr>
          <th scope="col">Time as written</th>
          <th scope="col">Sender</th>
          <th scope="col">Message</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((m) => (
          <tr key={m.seq}>
            <td className="chat-imp-num chat-imp-time">{m.sent_raw}</td>
            <td className="chat-imp-sender">{m.sender || <span className="chat-imp-muted">System</span>}</td>
            <td>{shortBody(m)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ResultBlock({ result, profiles }: { result: ChatImportResult; profiles: ChatProfileSummary[] }) {
  const status = STATUS[result.status] ?? STATUS.error;
  return (
    <section className="chat-imp-result" aria-label={result.filename}>
      <header className="chat-imp-result-head">
        <State mark={status.mark}>{status.word}</State>
        <span className="chat-imp-file">{result.filename}</span>
        {result.label && (
          <span className="id">
            {result.label}
            {result.version && result.version > 1 ? ` v${result.version}` : ""}
          </span>
        )}
      </header>
      {result.errors?.map((e) => (
        <div key={e} className="chat-imp-line">
          <State mark="error">{e}</State>
        </div>
      ))}
      {result.status !== "error" && (
        <dl className="chat-imp-facts">
          {result.title && (
            <>
              <dt>Title</dt>
              <dd>{result.title}</dd>
            </>
          )}
          {!!result.duplicate_of?.length && (
            <>
              <dt>Same file as</dt>
              <dd>
                {result.duplicate_of.map((l, i) => (
                  <span key={l}>
                    {i > 0 && ", "}
                    <span className="id">{l}</span>
                  </span>
                ))}
              </dd>
            </>
          )}
          {result.duplicate_elsewhere && (
            <>
              <dt>Also held</dt>
              <dd>The same bytes are already stored elsewhere</dd>
            </>
          )}
          {!!result.companions_queued && (
            <>
              <dt>Attachments</dt>
              <dd>
                <State mark="m-running">
                  {result.companions_queued} file{result.companions_queued === 1 ? "" : "s"} queued as attachments
                </State>
              </dd>
            </>
          )}
          {!!result.skipped?.length && (
            <>
              <dt>Not imported</dt>
              <dd>Subfolders skipped: {result.skipped.join(", ")}</dd>
            </>
          )}
          {result.preview && <PreviewFacts preview={result.preview} profiles={profiles} />}
          {result.preview_error && (
            <>
              <dt>Preview</dt>
              <dd>
                <State mark="warn">Not available: {result.preview_error}</State>
                <div className="chat-imp-muted">The original is stored. Adjust the format or date order after opening it.</div>
              </dd>
            </>
          )}
        </dl>
      )}
      {result.preview && <PreviewTable messages={result.preview.messages} />}
    </section>
  );
}

/** One block per imported file: status, evidence label, what was detected and a short preview. */
export function ImportResults({ results, profiles }: { results: ChatImportResult[]; profiles: ChatProfileSummary[] }) {
  if (!results.length) return null;
  const failed = results.filter((r) => r.status === "error").length;
  return (
    <div className="chat-imp-results" aria-live="polite">
      <div className="chat-imp-results-title">
        Results: {results.length - failed} of {results.length} stored
        {failed ? `, ${failed} failed` : ""}
      </div>
      {results.map((r) => (
        <ResultBlock key={r.request_id} result={r} profiles={profiles} />
      ))}
    </div>
  );
}
