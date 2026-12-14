import { App as AntApp, Alert, Input, Modal, Radio, Select } from "antd";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import { useEffect, useState } from "react";
import { LinkToClaimModal } from "@caseorg/viewers/pdf/LinkToClaimModal";
import { NewEventModal } from "../../chronology/EventForms";
import type { Precision } from "../types";
import { COMMENT_CATEGORIES, type CommentCategory } from "@caseorg/viewers/pdf/PdfReader";
import { anchorRange, useAddNote, useAddTags, type ChatAnchor, type NoteChat, type SeqRange } from "./api";

/** What a note or an evidence link is about: one message or a run of messages in one chat. */
export interface NoteTarget {
  chat: NoteChat;
  range: SeqRange;
  /** The loaded messages' text, for the dialog to show what is being annotated. */
  preview: string;
  /** For "Make an event": the chat's name and timezone, and the first message's time on the chat's own clock. */
  title?: string;
  timezone?: string;
  first?: { sent_local: string | null; sent_raw: string; precision: Precision };
}

export type NoteKind = "note" | "evidence" | "event" | "tag";
export type NoteDialog = { kind: NoteKind; target: NoteTarget } | null;

export function rangeLabel(r: SeqRange) {
  return r.from === r.to ? `message ${r.from}` : `messages ${r.from}–${r.to}`;
}

/** The "Add note…", "Add tag…", "Link to claim or proposition…" and "Make an event…" dialogs for chat messages. */
export function NoteDialogs({ dialog, onClose }: { dialog: NoteDialog; onClose: () => void }) {
  return (
    <>
      {dialog?.kind === "note" && <AddNoteModal target={dialog.target} onClose={onClose} />}
      {dialog?.kind === "evidence" && <AddEvidenceModal target={dialog.target} onClose={onClose} />}
      {dialog?.kind === "event" && <MakeEventModal target={dialog.target} onClose={onClose} />}
      {dialog?.kind === "tag" && <AddTagModal target={dialog.target} onClose={onClose} />}
    </>
  );
}

function Preview({ target }: { target: NoteTarget }) {
  return (
    <div>
      <div className="muted chat-small">
        <span className="id">{target.chat.label}</span> v{target.chat.version} · {rangeLabel(target.range)}
      </div>
      {target.preview && (
        <div className="quote chat-note-quote" aria-label="The messages">
          {target.preview}
        </div>
      )}
    </div>
  );
}

function AddNoteModal({ target, onClose }: { target: NoteTarget; onClose: () => void }) {
  const { message } = AntApp.useApp();
  const add = useAddNote(target.chat);
  const [category, setCategory] = useState<CommentCategory>("note");
  const [body, setBody] = useState("");
  const save = () =>
    body.trim() &&
    add.mutate(
      { range: target.range, body: body.trim(), category },
      { onSuccess: () => (message.success("Note added"), onClose()) },
    );
  return (
    <Modal
      open
      title={`Add a note to ${rangeLabel(target.range)}`}
      okText="Add note"
      onOk={save}
      okButtonProps={{ disabled: !body.trim(), loading: add.isPending }}
      onCancel={onClose}
      destroyOnHidden
      width={560}
    >
      <div className="chat-form">
        <Preview target={target} />
        <label id="chat-note-cat">Kind</label>
        <Radio.Group
          aria-labelledby="chat-note-cat"
          optionType="button"
          size="small"
          value={category}
          onChange={(e) => setCategory(e.target.value)}
          options={COMMENT_CATEGORIES.map((c) => ({ value: c.value, label: c.label }))}
        />
        <label htmlFor="chat-note-body">Note</label>
        <Input.TextArea
          id="chat-note-body"
          autoFocus
          autoSize={{ minRows: 3, maxRows: 10 }}
          maxLength={10000}
          value={body}
          onChange={(e) => setBody(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && (e.metaKey || e.ctrlKey) && save()}
        />
        {add.isError && <Alert type="error" showIcon title={add.error.message} />}
      </div>
    </Modal>
  );
}

/** Anchor the messages, then the reader's own "link passage" form. */
function AddEvidenceModal({ target, onClose }: { target: NoteTarget; onClose: () => void }) {
  const [anchor, setAnchor] = useState<ChatAnchor | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { chat, range } = target;
  useEffect(() => {
    let live = true;
    anchorRange(chat, range).then(
      (a) => live && setAnchor(a),
      (e: Error) => live && setError(e.message),
    );
    return () => {
      live = false;
    };
  }, [chat, range]);
  return <LinkToClaimModal open code={chat.code} anchor={anchor} anchorError={error} onClose={onClose} />;
}

/** The event's date and time from the first message, on the chat's own clock (as the export records it). */
export function eventStart(t: NoteTarget) {
  const m = t.first?.sent_local?.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(:\d{2})?/);
  if (!m) return { date_text: t.first?.sent_raw ?? "" };
  const time = t.first!.precision === "second" && m[3] ? `${m[2]}${m[3]}` : m[2];
  return { date: m[1], time, timezone: t.timezone ?? "", date_text: t.first!.sent_raw };
}

/** A chronology event taken from the messages: dated from the first message, cited as its original record. */
function MakeEventModal({ target, onClose }: { target: NoteTarget; onClose: () => void }) {
  const qc = useQueryClient();
  const { chat, range } = target;
  const start = eventStart(target);
  return (
    <NewEventModal
      open
      code={chat.code}
      title={`Make an event from ${rangeLabel(range)}`}
      initial={{ date: start.date, detail: { time: start.time ?? "", timezone: start.timezone ?? "", date_text: start.date_text } }}
      source={{
        anchor: async () => (await anchorRange(chat, range)).id,
        sourceText: `${target.title || chat.label}, ${rangeLabel(range)}`.slice(0, 300),
        wording: target.preview,
      }}
      onClose={() => {
        // A saved event shows on these messages (annotations share the comments key prefix).
        qc.invalidateQueries({ queryKey: ["comments", chat.code, chat.label, chat.version] });
        onClose();
      }}
    >
      <Preview target={target} />
      <p className="muted chat-small">
        Saved with these messages as its original record. The date and time are the first message's, on the chat's own
        clock.
      </p>
    </NewEventModal>
  );
}

/** Tag the messages in this case: pick existing tags or type new ones. */
function AddTagModal({ target, onClose }: { target: NoteTarget; onClose: () => void }) {
  const { message } = AntApp.useApp();
  const tags = useQuery({ queryKey: ["tags"], queryFn: () => api<{ id: number; name: string }[]>("tags") });
  const add = useAddTags(target.chat);
  const [picked, setPicked] = useState<string[]>([]);
  const byName = new Map((tags.data ?? []).map((t) => [t.name.toLowerCase(), t.id]));
  const save = () =>
    picked.length &&
    add.mutate(
      { range: target.range, tags: picked.map((p) => byName.get(p.trim().toLowerCase()) ?? p.trim()) },
      { onSuccess: () => (message.success(picked.length === 1 ? "Tag added" : "Tags added"), onClose()) },
    );
  return (
    <Modal
      open
      title={`Tag ${rangeLabel(target.range)}`}
      okText="Add"
      onOk={save}
      okButtonProps={{ disabled: !picked.length, loading: add.isPending }}
      onCancel={onClose}
      destroyOnHidden
      width={520}
    >
      <div className="chat-form">
        <Preview target={target} />
        <label htmlFor="chat-tag-pick">Tags</label>
        <Select
          id="chat-tag-pick"
          mode="tags"
          autoFocus
          loading={tags.isPending}
          placeholder="Choose a tag or type a new one"
          value={picked}
          onChange={(v: string[]) => setPicked(v.filter((x) => x.trim()).map((x) => x.slice(0, 60)))}
          options={(tags.data ?? []).map((t) => ({ value: t.name, label: t.name }))}
        />
        <p className="muted chat-small">Tags on messages are kept in this case only.</p>
        {add.isError && <Alert type="error" showIcon title={add.error.message} />}
      </div>
    </Modal>
  );
}
