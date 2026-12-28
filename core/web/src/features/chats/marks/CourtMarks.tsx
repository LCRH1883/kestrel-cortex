import { useMutation, useQueries, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Input, Modal } from "antd";
import { useMemo, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { chatKeys } from "../api";
import { refreshChatEvidence } from "../cache";
import { chatIndexKey } from "../ChatIndex";
import type { NoteChat, SeqRange } from "../notes/api";
import { marksIn, runsLabel, type ChatCourtMarks } from "./marks";

const enc = encodeURIComponent;
const url = (c: NoteChat, id?: number) =>
  `proceedings/${c.code}/chats/${enc(c.label)}/marks${id != null ? `/${id}` : ""}?v=${c.version}${c.generation != null ? `&gen=${c.generation}` : ""}`;
/** Under the chat's own key, so anything that refreshes the chat (its files, its messages) refreshes the marks. */
const key = (c: NoteChat) => [...chatKeys.source(c.code, c.label), "marks", c.version, c.generation ?? null] as const;

/** The "not for court" marks of several chats (one per timeline column), in the same order. */
export function useManyChatMarks(chats: NoteChat[]): (ChatCourtMarks | undefined)[] {
  const found = useQueries({
    queries: chats.map((c) => ({ queryKey: key(c), queryFn: () => api<ChatCourtMarks>(url(c)), enabled: c.generation != null })),
  });
  const stamp = found.map((q) => q.dataUpdatedAt).join(",");
  // eslint-disable-next-line react-hooks/exhaustive-deps -- recomputed when any query's data changes
  return useMemo(() => found.map((q) => q.data), [stamp, chats.length]);
}

export function useChatMarks(c: NoteChat | null): ChatCourtMarks | undefined {
  const list = useMemo(() => (c ? [c] : []), [c]);
  return useManyChatMarks(list)[0];
}

/** The same tag an evidence item carries, on a message: a lock and the words, never colour alone. */
export function NotForCourtTag({ count = 1 }: { count?: number }) {
  return (
    <span className="chat-marker chat-marker-court" title="Marked not for court: kept out of court papers and hosted AI. You still see it everywhere.">
      <span className="dot m-privileged" aria-hidden /> Not for court{count > 1 ? ` ×${count}` : ""}
    </span>
  );
}

export type CourtDialog = { kind: "mark" | "unmark"; chat: NoteChat; range: SeqRange; data?: ChatCourtMarks } | null;

const rangeWords = (r: SeqRange) => (r.from === r.to ? `message ${r.from}` : `messages ${r.from}–${r.to}`);

/** "Mark not for court…" and "Remove mark…" for a message or a run of messages in one chat. */
export function CourtMarkDialogs({ dialog, onClose }: { dialog: CourtDialog; onClose: () => void }) {
  if (!dialog) return null;
  return dialog.kind === "mark" ? <MarkModal {...dialog} onClose={onClose} /> : <UnmarkModal {...dialog} onClose={onClose} />;
}

function useRefresh(c: NoteChat) {
  const qc = useQueryClient();
  return () => Promise.all([refreshChatEvidence(qc, c.label), qc.invalidateQueries({ queryKey: chatIndexKey(c.code) })]);
}

function MarkModal({ chat, range, onClose }: { chat: NoteChat; range: SeqRange; onClose: () => void }) {
  const { message } = AntApp.useApp();
  const refresh = useRefresh(chat);
  const [reason, setReason] = useState("");
  const [name, setName] = useState("");
  const save = useMutation({
    mutationFn: () =>
      api<ChatCourtMarks>(url(chat), {
        method: "POST",
        body: JSON.stringify({ from_seq: range.from, to_seq: range.to, reason: reason.trim(), name: name.trim(), ...(chat.generation != null ? { gen: chat.generation } : {}) }),
      }),
    onSuccess: () => (refresh(), message.success(`Marked not for court: ${rangeWords(range)}`), onClose()),
  });
  return (
    <Modal open title={`Mark ${rangeWords(range)} not for court`} okText="Mark not for court" onOk={() => save.mutate()} okButtonProps={{ loading: save.isPending }} onCancel={onClose} destroyOnHidden width={520}>
      <div className="chat-form">
        <p className="chat-small">
          <span className="id">{chat.label}</span> v{chat.version} · {rangeWords(range)}. This is your own tag, like “privileged — not for court” on a whole
          item, for these messages only. Nothing is hidden from you. Exhibit copies, shareable binders and exports for others refuse these messages (and the
          files they sent), and a hosted AI is not sent them. A local AI still is.
        </p>
        <label htmlFor="chat-court-name">Name (optional, shown in Marked sections)</label>
        <Input id="chat-court-name" autoFocus maxLength={200} value={name} placeholder="Named by its messages when left empty"
          onChange={(e) => setName(e.target.value)} />
        <label htmlFor="chat-court-reason">Reason (optional, for your own record)</label>
        <Input.TextArea id="chat-court-reason" autoSize={{ minRows: 2, maxRows: 5 }} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} />
        {save.isError && <Alert type="error" showIcon title={save.error.message} />}
      </div>
    </Modal>
  );
}

function UnmarkModal({ chat, range, data, onClose }: { chat: NoteChat; range: SeqRange; data?: ChatCourtMarks; onClose: () => void }) {
  const { message } = AntApp.useApp();
  const refresh = useRefresh(chat);
  const marks = marksIn(data, range);
  const [reason, setReason] = useState("");
  const remove = useMutation({
    mutationFn: async () => {
      for (const m of marks) await api(url(chat, m.id), { method: "DELETE", body: JSON.stringify({ reason: reason.trim() }) });
    },
    onSuccess: () => (message.success(marks.length === 1 ? "Mark removed" : `${marks.length} marks removed`), onClose()),
    onSettled: refresh,
  });
  return (
    <Modal
      open
      title="Remove the not-for-court mark"
      okText={marks.length > 1 ? `Remove ${marks.length} marks` : "Remove mark"}
      onOk={() => marks.length && remove.mutate()}
      okButtonProps={{ loading: remove.isPending, disabled: !marks.length }}
      onCancel={onClose}
      destroyOnHidden
      width={520}
    >
      <div className="chat-form">
        {marks.length ? (
          <ul className="chat-court-list" aria-label="Marks that will be removed">
            {marks.map((m) => (
              <li key={m.id} className="chat-small">
                {m.name && <><b>{m.name}</b> · </>}<b>{runsLabel(m.runs)}</b> · set by {m.created_by ?? "unknown"} on {formatDate(m.created_at)}
                {m.reason && <div className="muted">“{m.reason}”</div>}
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted chat-small">No mark covers {rangeWords(range)}.</p>
        )}
        <p className="muted chat-small">A mark is removed whole, for all of its messages. The removal is kept in the chat's log with your name and the time.</p>
        <label htmlFor="chat-uncourt-reason">Reason (optional)</label>
        <Input.TextArea id="chat-uncourt-reason" autoSize={{ minRows: 2, maxRows: 5 }} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} />
        {remove.isError && <Alert type="error" showIcon title={remove.error.message} />}
      </div>
    </Modal>
  );
}
