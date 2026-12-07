import {
  ColumnWidthOutlined,
  CommentOutlined,
  CopyOutlined,
  FileTextOutlined,
  LinkOutlined,
  PaperClipOutlined,
  VerticalAlignTopOutlined,
  ColumnHeightOutlined,
  MessageOutlined,
} from "@ant-design/icons";
import { Button } from "antd";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import type { SeqMarks, SeqRange } from "./api";
import { rangeLabel } from "./NoteDialogs";

/** A run of messages being selected in one chat: where it started and where it now ends. */
export interface MsgRange {
  /** The chat (label) the run is in; a run never crosses chats. */
  chat: string;
  start: number;
  end: number;
}

export const seqRange = (r: MsgRange): SeqRange => ({ from: Math.min(r.start, r.end), to: Math.max(r.start, r.end) });
export const inRange = (r: MsgRange | null, chat: string, seq: number) => {
  if (!r || r.chat !== chat) return false;
  const { from, to } = seqRange(r);
  return seq >= from && seq <= to;
};

/** Shift+click, or "Extend selection to here": from the run's start, else from the selected message. */
export function extendRange(r: MsgRange | null, chat: string, seq: number, selected?: { chat: string; seq: number }): MsgRange {
  if (r && r.chat === chat) return { ...r, end: seq };
  if (selected && selected.chat === chat) return { chat, start: selected.seq, end: seq };
  return { chat, start: seq, end: seq };
}

/** One message as a line of plain text, for copying. */
export function messageLine(m: { sender: string; body: string }, time: string | null | undefined) {
  return `${time ? `[${time}] ` : ""}${m.sender ? `${m.sender}: ` : ""}${m.body}`;
}

export interface MessageMenuActions {
  /** The run the actions apply to: the selected run when the message is in it, else the message. */
  target: SeqRange;
  /** A run is being selected in this chat (so "Extend selection to here" applies). */
  canExtend: boolean;
  onNote: () => void;
  onEvidence: () => void;
  onStart: () => void;
  onExtend: () => void;
  onCopyText: () => void;
  onCopyLink: () => void;
  /** "Open in single chat" or "Open in side-by-side timeline"; null with a reason when it cannot. */
  open: { label: string; onSelect?: () => void; reason?: string };
  onOriginal: () => void;
}

/** The context menu of a chat message (single chat and side by side). */
export function messageMenuItems(a: MessageMenuActions): ContextMenuItem[] {
  const many = a.target.from !== a.target.to;
  const what = many ? ` to ${rangeLabel(a.target)}` : "";
  return [
    { key: "note", label: `Add note${what}…`, icon: <CommentOutlined />, onSelect: a.onNote },
    { key: "evidence", label: `Add as evidence${many ? ` (${rangeLabel(a.target)})` : ""}…`, icon: <PaperClipOutlined />, onSelect: a.onEvidence },
    { type: "divider" },
    { key: "start", label: "Start selection here", icon: <VerticalAlignTopOutlined />, onSelect: a.onStart },
    {
      key: "extend",
      label: "Extend selection to here (Shift+click)",
      icon: <ColumnHeightOutlined />,
      disabled: !a.canExtend,
      reason: "Start a selection in this chat first",
      onSelect: a.onExtend,
    },
    { type: "divider" },
    { key: "copy", label: many ? `Copy text of ${rangeLabel(a.target)}` : "Copy text", icon: <CopyOutlined />, onSelect: a.onCopyText },
    { key: "link", label: "Copy link to this message", icon: <LinkOutlined />, onSelect: a.onCopyLink },
    { type: "divider" },
    {
      key: "open",
      label: a.open.label,
      icon: a.open.label.includes("side") ? <ColumnWidthOutlined /> : <MessageOutlined />,
      disabled: !a.open.onSelect,
      reason: a.open.reason,
      onSelect: a.open.onSelect,
    },
    { key: "original", label: "Show in original", icon: <FileTextOutlined />, onSelect: a.onOriginal },
  ];
}

/** Note and evidence markers on a message: icon + count + word, never colour alone. */
export function NoteMarks({ marks }: { marks?: SeqMarks }) {
  if (!marks || (!marks.notes && !marks.uses)) return null;
  return (
    <span className="chat-markers chat-note-marks">
      {marks.notes > 0 && (
        <span className="chat-marker chat-marker-note">
          <CommentOutlined aria-hidden /> {marks.notes} {marks.notes === 1 ? "note" : "notes"}
        </span>
      )}
      {marks.uses > 0 && (
        <span className="chat-marker chat-marker-use">
          <PaperClipOutlined aria-hidden /> {marks.uses === 1 ? "evidence" : `evidence ×${marks.uses}`}
        </span>
      )}
    </span>
  );
}

/** The run being selected, in words, with what can be done with it. */
export function RangeBar({
  chatName,
  range,
  onNote,
  onEvidence,
  onCopy,
  onClear,
}: {
  chatName: string;
  range: SeqRange;
  onNote: () => void;
  onEvidence: () => void;
  onCopy: () => void;
  onClear: () => void;
}) {
  const n = range.to - range.from + 1;
  return (
    <div className="chat-rangebar" role="status">
      <span className="chat-rangebar-mark" aria-hidden />
      <span>
        <b>Selected:</b> {rangeLabel(range)} in {chatName} ({n} {n === 1 ? "message" : "messages"})
      </span>
      <span className="chat-rangebar-actions">
        <Button size="small" icon={<CommentOutlined />} onClick={onNote}>
          Add note…
        </Button>
        <Button size="small" icon={<PaperClipOutlined />} onClick={onEvidence}>
          Add as evidence…
        </Button>
        <Button size="small" icon={<CopyOutlined />} onClick={onCopy}>
          Copy text
        </Button>
        <Button size="small" type="text" onClick={onClear}>
          Clear
        </Button>
      </span>
    </div>
  );
}
