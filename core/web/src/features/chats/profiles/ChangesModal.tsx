import { Alert, Modal, Spin } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { targetHref } from "@caseorg/viewers/pdf/types";
import { chatUrl } from "@caseorg/ui/links/urls";
import { useChanges, type ChatRef } from "../api";
import { localFull, plural, utc } from "../format";
import type { ChatChanges, FormatProfile } from "../types";

const STATUS: Record<string, string> = {
  changed: "Read differently",
  gone: "No longer a message of its own",
  new: "New message",
};
const FIELD: Record<string, string> = {
  byte_end: "extent",
  sender: "sender",
  sent_local: "time",
  sent_at: "UTC time",
  kind: "kind",
  direction: "direction",
  body: "text",
  edited: "edited mark",
};

const KIND: Record<string, string> = {
  text: "text",
  media: "attachment",
  media_missing: "media not included",
  system: "system",
  deleted: "deleted",
  call: "call",
  location: "location",
  poll: "poll",
  contact: "contact card",
};

const seqs = (a: number, b: number) => (a === b ? `message ${a}` : `messages ${a}–${b}`);

/**
 * What moved between two readings of a chat. Notes, tags, events and uses stay on the reading they were made on;
 * the list says which of them still point at the same messages in the newer reading.
 */
export function ChangesModal({
  chat,
  version,
  to,
  profiles,
  onClose,
}: {
  chat: ChatRef;
  version: number;
  to: number | null;
  profiles: FormatProfile[];
  onClose: () => void;
}) {
  const q = useChanges(chat, null, to, true);
  return (
    <Modal open title="What changed between readings" footer={null} width={760} onCancel={onClose} destroyOnHidden>
      {q.isPending && <Spin />}
      {q.isError && <Alert type="error" showIcon title={q.error.message} />}
      {q.data && (
        <Report code={chat.code} label={chat.label} version={version} c={q.data} profiles={profiles} onClose={onClose} />
      )}
    </Modal>
  );
}

function Report({
  code,
  label,
  version,
  c,
  profiles,
  onClose,
}: {
  code: string;
  label: string;
  version: number;
  c: ChatChanges;
  profiles: FormatProfile[];
  onClose: () => void;
}) {
  const moved = c.counts.changed + c.counts.gone + c.counts.new;
  const fmt = (p: ChatChanges["old"]["profile"]) =>
    p
      ? `${profiles.find((x) => x.key === p.key)?.label ?? p.key}${p.version ? `, version ${p.version}` : ""}`
      : "format not recorded";
  return (
    <div className="chat-changes">
      <p>
        Generation {c.old.generation} ({fmt(c.old.profile)}, {plural(c.old.messages, "message")}) → generation{" "}
        {c.new.generation} ({fmt(c.new.profile)}, {plural(c.new.messages, "message")}).
      </p>
      <p>
        <b>{moved === 0 ? "Nothing moved." : `${plural(moved, "change")}:`}</b>{" "}
        {moved > 0 &&
          [
            c.counts.changed && `${c.counts.changed} read differently`,
            c.counts.gone && `${c.counts.gone} no longer a message of their own`,
            c.counts.new && `${c.counts.new} new`,
          ]
            .filter(Boolean)
            .join(", ")}
        <span className="muted"> · {c.counts.same.toLocaleString()} unchanged</span>
      </p>

      {c.work.length > 0 && (
        <>
          <h4 className="chat-prof-h">Notes, tags, events and evidence uses on the older reading</h4>
          <ul className="chat-changes-work">
            {c.work.map((w) => (
              <li key={w.anchor_id}>
                <span className={`dot ${w.unchanged ? "m-ok" : "m-warn"}`} aria-hidden />{" "}
                <RefLink
                  to={chatUrl(code, label, {
                    v: version,
                    gen: c.old.generation,
                    anchor: w.anchor_id,
                  })}
                  onClick={onClose}
                >
                  {seqs(w.from_seq, w.to_seq)}
                </RefLink>{" "}
                <span className="muted chat-small">
                  {[
                    w.notes && plural(w.notes, "note"),
                    w.tags && plural(w.tags, "tag"),
                    w.events && plural(w.events, "event"),
                    w.uses.length && plural(w.uses.length, "evidence use"),
                  ]
                    .filter(Boolean)
                    .join(", ")}
                </span>
                <div className="chat-small">
                  {w.unchanged ? (
                    <>Same messages in the newer reading: {seqs(w.new_from_seq!, w.new_to_seq!)}.</>
                  ) : [
                    w.statuses.includes("changed") && "Cited messages read differently in the newer reading.",
                    w.statuses.includes("gone") && "Cited messages are missing from the newer reading.",
                  ].filter(Boolean).join(" ")}
                </div>
                {w.quote && <div className="muted chat-small chat-changes-quote">{w.quote}</div>}
                {w.uses.length > 0 && (
                  <ul aria-label="Evidence uses">
                    {w.uses.map((use) => (
                      <li key={use.id}>
                        {use.direction_label} <RefLink to={targetHref(code, use)} onClick={onClose}>{use.target}</RefLink>
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        </>
      )}

      {c.rows.length > 0 && (
        <>
          <h4 className="chat-prof-h">Messages that moved</h4>
          <ol className="chat-changes-rows">
            {c.rows.map((r, i) => (
              <li key={i}>
                <div>
                  <b>{STATUS[r.status]}</b>
                  {r.fields.length > 0 && (
                    <span className="muted"> · {r.fields.map((f) => FIELD[f] ?? f).join(", ")}</span>
                  )}
                </div>
                {r.old && <Side tag={`Before (message ${r.old.seq})`} s={r.old} />}
                {r.new && <Side tag={`After (message ${r.new.seq})`} s={r.new} />}
              </li>
            ))}
          </ol>
          {c.truncated && <p className="muted chat-small">Only the first {c.rows.length} are listed.</p>}
        </>
      )}
    </div>
  );
}

function Side({ tag, s }: { tag: string; s: NonNullable<ChatChanges["rows"][number]["old"]> }) {
  return (
    <div className="chat-changes-side chat-small">
      <span className="muted">{tag}:</span> <span className="num">{localFull(s.sent_local) ?? "no time"} {s.sent_at && `(${utc(s.sent_at)})`}</span> ·{" "}
      <b>{s.sender || "System"}</b> · {KIND[s.kind] ?? s.kind}
      {s.body && <div className="chat-text">{s.body}</div>}
    </div>
  );
}
