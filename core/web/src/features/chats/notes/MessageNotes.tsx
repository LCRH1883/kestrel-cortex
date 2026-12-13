import { CalendarOutlined, CheckCircleOutlined, CloseOutlined, CommentOutlined, TagOutlined, DeleteOutlined, EditOutlined, PaperClipOutlined, RedoOutlined } from "@ant-design/icons";
import { Alert, Button, Input, Popconfirm, Select } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { COMMENT_CATEGORIES, type CommentCategory } from "@caseorg/viewers/pdf/PdfReader";
import { targetHref, targetTitle } from "@caseorg/viewers/pdf/types";
import { useNoteActions, useRemoveTag, type ChatNoteComment, type ChatNotes, type NoteChat } from "./api";
import { rangeLabel } from "./NoteDialogs";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

const CATEGORY: Record<string, string> = Object.fromEntries(COMMENT_CATEGORIES.map((c) => [c.value, c.label]));

/** Right panel: notes on anchors covering this message (edit, resolve, delete), its tags, evidence uses and events. */
export function MessageNotes({
  chat,
  notes,
  seq,
  onAddNote,
  onAddTag,
  onAddEvidence,
  onAddEvent,
}: {
  chat: NoteChat;
  notes: ChatNotes;
  seq: number;
  onAddNote: () => void;
  onAddTag: () => void;
  onAddEvidence: () => void;
  onAddEvent: () => void;
}) {
  const covering = notes.annotations.filter((a) => a.from_seq <= seq && seq <= a.to_seq);
  const anchors = new Map(covering.map((a) => [a.anchor_id, a]));
  const items = covering.flatMap((a) => a.comments.map((c) => ({ a, c })));
  const uses = notes.uses.filter((u) => anchors.has(u.anchor_id));
  // One row per event, even when several anchors over this message cite it.
  const events = [...new Map(covering.flatMap((a) => (a.events ?? []).map((e) => [e.id, { a, e }] as const))).values()];
  const tags = covering.flatMap((a) => (a.tags ?? []).map((t) => ({ a, t })));
  const removeTag = useRemoveTag(chat);
  return (
    <PanelSection title="Notes and evidence" count={items.length + tags.length + uses.length + events.length}>
      {notes.error && <Alert type="error" showIcon title={notes.error.message} style={{ margin: "0 12px" }} />}
      {!items.length && !tags.length && !uses.length && !events.length && (
        <p className="muted chat-side-pad">No notes, tags, evidence links or events on this message.</p>
      )}
      {tags.length > 0 && (
        <ul className="chat-tags" aria-label="Tags on this message">
          {tags.map(({ a, t }) => (
            <li key={t.id} className="chat-tag">
              <TagOutlined aria-hidden /> {t.name}
              {a.from_seq !== a.to_seq && <span className="muted"> ({rangeLabel({ from: a.from_seq, to: a.to_seq })})</span>}
              <Button
                size="small"
                type="text"
                icon={<CloseOutlined />}
                aria-label={`Remove tag ${t.name}`}
                loading={removeTag.isPending && removeTag.variables === t.id}
                onClick={() => removeTag.mutate(t.id)}
              />
            </li>
          ))}
        </ul>
      )}
      {removeTag.isError && <Alert type="error" showIcon title={removeTag.error.message} style={{ margin: "0 12px" }} />}
      <ul className="chat-notes" aria-label="Notes on this message">
        {items.map(({ a, c }) => (
          <NoteItem key={c.id} chat={chat} c={c} where={a.from_seq === a.to_seq ? null : rangeLabel({ from: a.from_seq, to: a.to_seq })} />
        ))}
      </ul>
      {uses.length > 0 && (
        <ul className="chat-notes" aria-label="Evidence uses of this message">
          {uses.map((u) => {
            const a = anchors.get(u.anchor_id)!;
            return (
              <li key={u.id} className="chat-note">
                <div className="chat-note-head">
                  <PaperClipOutlined aria-hidden /> <b>{u.direction_label}</b>
                  <RefLink to={targetHref(chat.code, u)}>{u.target}</RefLink>
                  {a.from_seq !== a.to_seq && <span className="muted">({rangeLabel({ from: a.from_seq, to: a.to_seq })})</span>}
                </div>
                <div className="chat-small">{targetTitle(u)}</div>
                {u.explanation && <div className="chat-text">{u.explanation}</div>}
              </li>
            );
          })}
        </ul>
      )}
      {events.length > 0 && (
        <ul className="chat-notes" aria-label="Events made from this message">
          {events.map(({ a, e }) => (
            <li key={e.id} className="chat-note">
              <div className="chat-note-head">
                <CalendarOutlined aria-hidden /> <b>Event</b> <span className="num">{e.date_label}</span>
                {a.from_seq !== a.to_seq && <span className="muted">({rangeLabel({ from: a.from_seq, to: a.to_seq })})</span>}
              </div>
              <RefLink to={chronologyEventUrl(chat.code, e.id)}>{e.description}</RefLink>
            </li>
          ))}
        </ul>
      )}
      <div className="chat-notes-add">
        <Button size="small" icon={<CommentOutlined />} onClick={onAddNote}>
          Add note…
        </Button>
        <Button size="small" icon={<TagOutlined />} onClick={onAddTag}>
          Add tag…
        </Button>
        <Button size="small" icon={<PaperClipOutlined />} onClick={onAddEvidence}>
          Link to claim or proposition…
        </Button>
        <Button size="small" icon={<CalendarOutlined />} onClick={onAddEvent}>
          Make an event…
        </Button>
      </div>
    </PanelSection>
  );
}

function NoteItem({ chat, c, where }: { chat: NoteChat; c: ChatNoteComment; where: string | null }) {
  const { patch, remove } = useNoteActions(chat);
  const [editing, setEditing] = useState(false);
  const [body, setBody] = useState(c.body);
  const [category, setCategory] = useState<CommentCategory>(c.category);
  const error = patch.error ?? remove.error;
  return (
    <li className={`chat-note${c.resolved ? " is-resolved" : ""}`}>
      <div className="chat-note-head">
        <CommentOutlined aria-hidden /> <b>{c.category_label ?? CATEGORY[c.category] ?? c.category}</b>
        {c.resolved && (
          <span className="chat-status">
            <CheckCircleOutlined aria-hidden /> Resolved
          </span>
        )}
        {where && <span className="muted">({where})</span>}
      </div>
      {editing ? (
        <div className="chat-form">
          <Select size="small" aria-label="Kind" value={category} onChange={setCategory} options={COMMENT_CATEGORIES.map((x) => ({ value: x.value, label: x.label }))} />
          <Input.TextArea aria-label="Note" autoSize={{ minRows: 2, maxRows: 8 }} value={body} onChange={(e) => setBody(e.target.value)} />
          <span className="ctl-inline">
            <Button
              size="small"
              type="primary"
              disabled={!body.trim()}
              loading={patch.isPending}
              onClick={() => patch.mutate({ id: c.id, body: body.trim(), category }, { onSuccess: () => setEditing(false) })}
            >
              Save
            </Button>
            <Button size="small" onClick={() => (setEditing(false), setBody(c.body), setCategory(c.category))}>
              Cancel
            </Button>
          </span>
        </div>
      ) : (
        <div className="chat-text">{c.body}</div>
      )}
      <div className="chat-note-meta muted chat-small">
        {c.created_by ?? "Unknown"} · {formatDateTime(c.created_at)}
      </div>
      {!editing && (
        <span className="chat-note-actions">
          <Button size="small" type="text" icon={<EditOutlined />} onClick={() => setEditing(true)}>
            Edit
          </Button>
          <Button
            size="small"
            type="text"
            icon={c.resolved ? <RedoOutlined /> : <CheckCircleOutlined />}
            loading={patch.isPending}
            onClick={() => patch.mutate({ id: c.id, resolved: !c.resolved })}
          >
            {c.resolved ? "Reopen" : "Resolve"}
          </Button>
          <Popconfirm title="Delete this note?" okText="Delete" okButtonProps={{ danger: true }} onConfirm={() => remove.mutate(c.id)}>
            <Button size="small" type="text" danger icon={<DeleteOutlined />}>
              Delete
            </Button>
          </Popconfirm>
        </span>
      )}
      {error && <Alert type="error" showIcon title={error.message} />}
    </li>
  );
}
