import { App as AntApp, Alert, Input, Modal, Radio } from "antd";
import { useEffect, useState } from "react";
import { LinkToClaimModal } from "@caseorg/viewers/pdf/LinkToClaimModal";
import { COMMENT_CATEGORIES, type CommentCategory } from "@caseorg/viewers/pdf/PdfReader";
import { anchorRange, useAddNote, type ChatAnchor, type NoteChat, type SeqRange } from "./api";

/** What a note or an evidence link is about: one message or a run of messages in one chat. */
export interface NoteTarget {
  chat: NoteChat;
  range: SeqRange;
  /** The loaded messages' text, for the dialog to show what is being annotated. */
  preview: string;
}

export type NoteDialog = { kind: "note" | "evidence"; target: NoteTarget } | null;

export function rangeLabel(r: SeqRange) {
  return r.from === r.to ? `message ${r.from}` : `messages ${r.from}–${r.to}`;
}

/** The "Add note…" and "Add as evidence…" dialogs for chat messages. */
export function NoteDialogs({ dialog, onClose }: { dialog: NoteDialog; onClose: () => void }) {
  return (
    <>
      {dialog?.kind === "note" && <AddNoteModal target={dialog.target} onClose={onClose} />}
      {dialog?.kind === "evidence" && <AddEvidenceModal target={dialog.target} onClose={onClose} />}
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
