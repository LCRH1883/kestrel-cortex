import { App as AntApp, Alert, Input, Modal, Radio, Select } from "antd";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import { Fragment, useEffect, useMemo, useState } from "react";
import { LinkToClaimModal } from "@caseorg/viewers/pdf/LinkToClaimModal";
import { usePassageTools } from "@caseorg/viewers/source/passageTools";
import { useReadOnly } from "@caseorg/viewers/source/readOnly";
import { NewEventModal } from "../../chronology/EventForms";
import type { Precision } from "../types";
import { COMMENT_CATEGORIES, type CommentCategory } from "@caseorg/viewers/pdf/PdfReader";
import { anchorRange, useAddNote, useAddTags, type ChatAnchor, type NoteChat, type SeqRange } from "./api";
import { eventStart } from "./selectionActions";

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

export type NoteKind = "note" | "evidence" | "event" | "tag" | "flag" | "proposition";
export type NoteDialog = { kind: NoteKind; target: NoteTarget } | null;

export function rangeLabel(r: SeqRange) {
  return r.from === r.to ? `message ${r.from}` : `messages ${r.from}–${r.to}`;
}

export function NoteDialogs({ dialog, onClose }: { dialog: NoteDialog; onClose: () => void }) {
  const readOnly = useReadOnly();
  if (readOnly || !dialog) return null;
  const { kind, target } = dialog;
  const { chat, range } = target;
  const key = JSON.stringify([kind, chat.code, chat.label, chat.version, chat.generation, range.from, range.to]);
  return (
    <Fragment key={key}>
      {kind === "note" && <AddNoteModal target={target} onClose={onClose} />}
      {kind === "evidence" && <AddEvidenceModal target={target} onClose={onClose} />}
      {kind === "event" && <MakeEventModal target={target} onClose={onClose} />}
      {kind === "tag" && <AddTagModal target={target} onClose={onClose} />}
      {(kind === "flag" || kind === "proposition") && <ChatPassageDialog tool={kind} target={target} onClose={onClose} />}
    </Fragment>
  );
}

function ChatPassageDialog({ tool, target, onClose }: { tool: "flag" | "proposition"; target: NoteTarget; onClose: () => void }) {
  const tools = usePassageTools();
  const resolve = useRangeAnchor(target);
  const code = target.chat.code;
  const request = useMemo(() => ({ code, tool, resolve }), [code, tool, resolve]);
  return tools?.items.some(({ key }) => key === tool) ? <tools.Dialog request={request} onClose={onClose} /> : null;
}

/** Share resolution within one dialog, including repeated effects and retries after a save failure. */
function useRangeAnchor({ chat, range }: NoteTarget) {
  return useMemo(() => {
    let pending: Promise<ChatAnchor> | undefined;
    return () => pending ??= anchorRange(chat, range).catch((error: unknown) => {
      pending = undefined;
      throw error;
    });
  }, [chat, range]);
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
  const resolve = useRangeAnchor(target);
  useEffect(() => {
    let live = true;
    resolve().then(
      (a) => live && setAnchor(a),
      (e: Error) => live && setError(e.message),
    );
    return () => {
      live = false;
    };
  }, [resolve]);
  return <LinkToClaimModal open code={target.chat.code} anchor={anchor} anchorError={error} onClose={onClose} />;
}

/** A chronology event taken from the messages: dated from the first message, cited as its original record. */
function MakeEventModal({ target, onClose }: { target: NoteTarget; onClose: () => void }) {
  const qc = useQueryClient();
  const resolve = useRangeAnchor(target);
  const { chat, range } = target;
  const claims = useQuery({
    queryKey: ["claims", chat.code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${chat.code}/claims`),
  });
  const start = eventStart(target.first, target.timezone);
  return (
    <NewEventModal
      open
      code={chat.code}
      title={`Make an event from ${rangeLabel(range)}`}
      claims={claims.data}
      initial={{ date: start.date, detail: { time: start.time ?? "", timezone: start.timezone ?? "", date_text: start.date_text } }}
      source={{
        anchor: async () => (await resolve()).id,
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
