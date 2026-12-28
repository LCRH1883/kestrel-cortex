import {
  CalendarOutlined,
  CloseOutlined,
  ColumnWidthOutlined,
  CommentOutlined,
  CopyOutlined,
  FileTextOutlined,
  LinkOutlined,
  LockOutlined,
  PaperClipOutlined,
  UnlockOutlined,
  VerticalAlignTopOutlined,
  ColumnHeightOutlined,
  MessageOutlined,
  TagOutlined,
  FilePdfOutlined,
} from "@caseorg/ui/icons";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { Button } from "antd";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import type { SeqMarks, SeqRange } from "./api";
import { NotForCourtTag } from "../marks/CourtMarks";
import { rangeLabel } from "./NoteDialogs";
import { ChatEvidenceButtons, type ChatEvidenceAction } from "./ChatEvidenceActions";
import "./notes.css";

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

/** Hover text for a sender: the name shown, and how the export wrote it when you renamed it. */
export function senderTitle(m: { sender: string; name?: string; phone?: string }) {
  const raw = m.phone ? `${m.sender} · ${m.phone}` : m.sender;
  return m.name && m.name !== m.sender ? `${m.name} (written as “${raw}”)` : raw;
}

/** One message as a line of plain text, for copying. Uses the sender as the export wrote it. */
export function messageLine(m: { sender: string; body: string }, time: string | null | undefined) {
  return `${time ? `[${time}] ` : ""}${m.sender ? `${m.sender}: ` : ""}${m.body}`;
}

export interface MessageMenuActions {
  /** The run the actions apply to: the selected run when the message is in it, else the message. */
  target: SeqRange;
  /** A run is being selected in this chat (so "Extend selection to here" applies). */
  canExtend: boolean;
  onNote?: () => void;
  onTag?: () => void;
  evidenceActions?: ChatEvidenceAction[];
  /** "Mark not for court" / "Remove mark": `marked` = how many messages of the target carry a mark. */
  court?: { marked: number; onMark: () => void; onRemove: () => void };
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
    ...(a.onNote ? [{ key: "note", label: `Add note${what}…`, icon: <CommentOutlined />, onSelect: a.onNote }] : []),
    ...(a.onTag ? [{ key: "tag", label: `Add tag${what}…`, icon: <TagOutlined />, onSelect: a.onTag }] : []),
    ...(a.evidenceActions ?? []).map((action) => ({
      ...action,
      label: many ? `${action.label.replace(/…$/, "")} (${rangeLabel(a.target)})…` : action.label,
    })),
    ...(a.court
      ? ([
          { type: "divider" },
          { key: "court", label: `Mark not for court${many ? ` (${rangeLabel(a.target)})` : ""}…`, icon: <LockOutlined />, onSelect: a.court.onMark },
          {
            key: "uncourt",
            label: "Remove not-for-court mark…",
            icon: <UnlockOutlined />,
            disabled: !a.court.marked,
            reason: many ? "None of these messages is marked not for court" : "This message is not marked not for court",
            onSelect: a.court.onRemove,
          },
        ] satisfies ContextMenuItem[])
      : []),
    ...(a.onNote || a.onTag || a.evidenceActions?.length || a.court ? [{ type: "divider" } as const] : []),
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

/**
 * The context menu of a private import's message side by side. Notes, tags, events and court marks belong to
 * filed chats; add a private message to evidence from its import first.
 */
export function privateMenuItems(a: {
  target: SeqRange;
  canExtend: boolean;
  onStart: () => void;
  onExtend: () => void;
  onCopyText: () => void;
  onCopyLink: () => void;
  onOpen: () => void;
  onDetails: () => void;
}): ContextMenuItem[] {
  const many = a.target.from !== a.target.to;
  return [
    { key: "open", label: "Open in private import", icon: <MessageOutlined />, onSelect: a.onOpen },
    { key: "details", label: "Show details", icon: <FileTextOutlined />, onSelect: a.onDetails },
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
  ];
}

/** Note and evidence markers on a message: icon + count + word, never colour alone. */
export function NoteMarks({ marks }: { marks?: SeqMarks }) {
  if (!marks || (!marks.notes && !marks.uses && !marks.events && !marks.tags.length && !marks.court?.length)) return null;
  return (
    <span className="chat-markers chat-note-marks">
      {!!marks.court?.length && <NotForCourtTag count={marks.court.length} />}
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
      {marks.tags.map((t) => (
        <span key={t} className="chat-marker chat-marker-tag">
          <TagOutlined aria-hidden /> {t}
        </span>
      ))}
      {marks.events > 0 && (
        <span className="chat-marker chat-marker-event">
          <CalendarOutlined aria-hidden /> {marks.events === 1 ? "event" : `${marks.events} events`}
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
  onTag,
  evidenceActions = [],
  onCourt,
  onExhibit,
  onCopy,
  onClear,
}: {
  chatName: string;
  range: SeqRange;
  onNote?: () => void;
  onTag?: () => void;
  evidenceActions?: ChatEvidenceAction[];
  onCourt?: () => void;
  onExhibit?: () => void;
  onCopy: () => void;
  onClear: () => void;
}) {
  const n = range.to - range.from + 1;
  const actions = [
    ...(onNote ? [{ key: "note", label: "Add note…", icon: <CommentOutlined />, onSelect: onNote }] : []),
    ...(onTag ? [{ key: "tag", label: "Add tag…", icon: <TagOutlined />, onSelect: onTag }] : []),
    ...evidenceActions,
    ...(onCourt ? [{ key: "court", label: "Mark not for court…", icon: <LockOutlined />, onSelect: onCourt }] : []),
    ...(onExhibit ? [{ key: "exhibit", label: "Make exhibit PDF…", icon: <FilePdfOutlined />, onSelect: onExhibit }] : []),
    { key: "copy", label: "Copy text", icon: <CopyOutlined />, onSelect: onCopy },
  ];
  // Two buttons in the bar; the rest under ⋯.
  const first = actions.filter(({ key }) => key === "evidence" || key === "exhibit");
  const shown = first.length ? first : actions.filter(({ key }) => key === "copy");
  return (
    <div className="bulk-bar chat-rangebar" role="group" aria-label="Selected messages">
      <span role="status"><b>{n} selected</b> <span className="chat-rangebar-where">{rangeLabel(range)} in {chatName}</span></span>
      <ChatEvidenceButtons actions={shown} />
      <MoreMenu label="More actions for the selected messages" items={actions.filter((x) => !shown.includes(x))} />
      <Button size="small" type="text" icon={<CloseOutlined />} aria-label="Clear" title="Clear the selection" onClick={onClear} />
    </div>
  );
}
