import { InfoCircleOutlined } from "@caseorg/ui/icons";
import { PartySelect, type PartyOption } from "@caseorg/ui/parties/PartySelect";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, Modal, Radio, Select } from "antd";
import { useState } from "react";
import { createCourtDate, deleteCourtDate, updateCourtDate, type CourtDateItem } from "../calendar/api";
import { courtTimeInput } from "../calendar/courtTime";
import { NOT_CHECKED, REPLY_BASES, replyBody, replyProblem, startingDays, type ReplyDraft } from "./replyDates";
import type { RegisterFamilyDetail } from "./types";

const OTHER = "other";

/** Our side replies to what someone else filed, when there is only one of us; otherwise the person says who. */
function likelyReplier(doc: RegisterFamilyDetail, parties: PartyOption[]): number | null {
  const ours = parties.filter((p) => p.side === "ours" && p.status !== "removed");
  return doc.filed_by === "other" && ours.length === 1 ? ours[0].id : null;
}

/** Add or change a document's reply date. A person gives the date and its source; nothing is worked out here. */
export function ReplyDateModal({ code, doc, parties, row, onClose }: {
  code: string;
  doc: RegisterFamilyDetail;
  parties: PartyOption[];
  /** The date to change; null for a new one. */
  row: CourtDateItem | null;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const { modal } = App.useApp();
  const wasDue = row ? courtTimeInput(row.start_at, row.timezone).slice(0, 10) : undefined;
  const [draft, setDraft] = useState<ReplyDraft>(() => ({
    party: row ? row.reply_party?.id ?? null : likelyReplier(doc, parties),
    due: wasDue ?? "", basis: row?.basis ?? "", note: row?.basis_note ?? "",
    from: row?.counted_from ?? "", event: row?.counted_event?.id ?? null,
  }));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const change = (part: Partial<ReplyDraft>) => {
    setError(null);
    setDraft((d) => ({ ...d, ...part }));
  };

  const starts = startingDays(doc.events, (day) => formatDate(day));
  const key = (event: number, day: string) => `${event}|${day}`;
  const known = starts.find((s) => s.event === draft.event && s.day === draft.from);
  const [other, setOther] = useState(!starts.length || (!!draft.from && !known));
  const worked = draft.basis === "worked_out";

  async function finish(work: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await work();
      await queryClient.invalidateQueries({ queryKey: ["court-dates", code] });
      void queryClient.invalidateQueries({ queryKey: ["calendar-preview", code] });
      onClose();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  function save() {
    const problem = replyProblem(draft);
    if (problem) return setError(problem);
    const body = replyBody(doc.id, draft, wasDue);
    void finish(() => (row ? updateCourtDate(code, row.id, body) : createCourtDate(code, { kind: "deadline", ...body })));
  }
  const remove = () => modal.confirm({
    title: "Remove this reply date?",
    content: "It is also removed from the court calendar. The document is not changed.",
    okText: "Remove date", okButtonProps: { danger: true },
    onOk: () => finish(() => deleteCourtDate(code, row!.id)),
  });

  return (
    <Modal open title="Reply date" width={560} onCancel={onClose} destroyOnHidden
      footer={
        <div className="reply-foot">
          {row && <Button danger onClick={remove}>Remove date</Button>}
          <span />
          <Button onClick={onClose}>Cancel</Button>
          <Button type="primary" loading={busy} onClick={save}>Save</Button>
        </div>
      }>
      <form className="reply-form" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <p className="muted">For {doc.display_label}</p>
        {error && <Alert type="error" showIcon title={error} />}
        <div className="reply-pair">
          <div className="reply-field">
            <label htmlFor="reply-party">Who must reply</label>
            <PartySelect id="reply-party" parties={parties} value={draft.party} onChange={(party) => change({ party })} />
          </div>
          <div className="reply-field">
            <label htmlFor="reply-due">Reply by</label>
            <Input id="reply-due" type="date" value={draft.due} onChange={(e) => change({ due: e.target.value })} />
          </div>
        </div>
        <div className="reply-field">
          <span id="reply-basis">Where does this date come from?</span>
          <Radio.Group aria-labelledby="reply-basis" className="reply-bases" value={draft.basis} options={REPLY_BASES}
            onChange={(e) => {
              const basis: ReplyDraft["basis"] = e.target.value;
              // A rule is not an order or a letter: the note goes with the answer it was written for.
              const switched = (basis === "worked_out") !== worked;
              change({ basis, note: switched ? (basis === (row?.basis ?? "") ? row?.basis_note ?? "" : "") : draft.note });
            }} />
        </div>
        {worked ? (
          <div className="reply-pair">
            <div className="reply-field">
              <label htmlFor="reply-note">Rule used</label>
              <Input id="reply-note" value={draft.note} maxLength={300} placeholder="Rule and number of days"
                onChange={(e) => change({ note: e.target.value })} />
            </div>
            <div className="reply-field">
              <label htmlFor={starts.length ? "reply-start" : "reply-from"}>Counted from</label>
              {starts.length > 0 && (
                <Select id="reply-start" placeholder="Choose a day" value={other ? OTHER : known && key(known.event, known.day)}
                  options={[...starts.map((s) => ({ value: key(s.event, s.day), label: s.label })), { value: OTHER, label: "Another day" }]}
                  onChange={(value: string) => {
                    const picked = starts.find((s) => key(s.event, s.day) === value);
                    setOther(!picked);
                    change(picked ? { event: picked.event, from: picked.day } : { event: null });
                  }} />
              )}
              {other && (
                <Input id="reply-from" type="date" aria-label="Counted from: the day" value={draft.from}
                  onChange={(e) => change({ from: e.target.value, event: null })} />
              )}
            </div>
          </div>
        ) : draft.basis && (
          <div className="reply-field">
            <label htmlFor="reply-note">Order, letter or page (optional)</label>
            <Input id="reply-note" value={draft.note} maxLength={300} onChange={(e) => change({ note: e.target.value })} />
          </div>
        )}
        <p className="reply-note"><InfoCircleOutlined aria-hidden /> {NOT_CHECKED}</p>
        <button type="submit" className="sr-only" tabIndex={-1} aria-hidden>Save</button>
      </form>
    </Modal>
  );
}
