import { App as AntApp } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { chatTimelineUrl, chatUrl } from "@caseorg/ui/links/urls";
import { useManyChatNotes, type NoteChat, type SeqRange } from "../notes/api";
import { MessageNotes } from "../notes/MessageNotes";
import { NoteDialogs, type NoteDialog } from "../notes/NoteDialogs";
import { extendRange, inRange, messageLine, messageMenuItems, RangeBar, seqRange, type MsgRange } from "../notes/messageMenu";
import type { MessageExtras } from "./GridRows";
import { clock } from "./rows";
import type { TimelineColumn, TimelineMessage } from "./types";

/**
 * Notes, evidence links, the run of messages being selected (within one chat) and the message
 * context menu, for the side-by-side grid. Annotations are loaded per column.
 */
export function useTimelineNotes({
  code,
  sources,
  columns,
  tz,
  selected,
  onSelect,
}: {
  code: string;
  sources: string[];
  columns: TimelineColumn[];
  tz: string;
  selected?: string;
  onSelect: (m: TimelineMessage) => void;
}) {
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const chats = useMemo<NoteChat[]>(
    () => columns.map((c) => ({ code, label: c.label, version: c.version, generation: c.generation })),
    [code, columns],
  );
  const notes = useManyChatNotes(chats);
  const [range, setRange] = useState<MsgRange | null>(null);
  const key = sources.join(",");
  useEffect(() => setRange(null), [key]);
  const [dialog, setDialog] = useState<NoteDialog>(null);
  const [original, setOriginal] = useState<{ seq: number; n: number; col: number }>();
  const messagesRef = useRef<TimelineMessage[]>([]);

  const label = (m: TimelineMessage) => columns[m.col]?.label ?? String(m.col);
  const textOf = (col: number, r: SeqRange) =>
    messagesRef.current
      .filter((m) => m.col === col && m.seq >= r.from && m.seq <= r.to)
      .sort((a, b) => a.seq - b.seq)
      .map((m) => messageLine(m, clock(Date.parse(m.at), tz)))
      .join("\n");
  const copy = (text: string, what: string) =>
    navigator.clipboard.writeText(text).then(
      () => message.success(`${what} copied`),
      () => message.error(`Could not copy the ${what.toLowerCase()}`),
    );
  const openDialog = (kind: "note" | "evidence", col: number, r: SeqRange) => {
    const chat = chats[col];
    if (chat?.generation != null) setDialog({ kind, target: { chat, range: r, preview: textOf(col, r) } });
  };
  const selectedMsg = selected ? messagesRef.current.find((m) => m.id === selected) : undefined;
  const extend = (m: TimelineMessage) =>
    setRange((r) => extendRange(r, label(m), m.seq, selectedMsg ? { chat: label(selectedMsg), seq: selectedMsg.seq } : undefined));

  const extras: MessageExtras = {
    marks: (m) => notes[m.col]?.index.get(m.seq),
    ranged: (m) => inRange(range, label(m), m.seq),
    menu: (m) => {
      const l = label(m);
      const c = columns[m.col];
      const target = inRange(range, l, m.seq) ? seqRange(range!) : { from: m.seq, to: m.seq };
      return messageMenuItems({
        target,
        canExtend: range?.chat === l,
        onNote: () => openDialog("note", m.col, target),
        onEvidence: () => openDialog("evidence", m.col, target),
        onStart: () => setRange({ chat: l, start: m.seq, end: m.seq }),
        onExtend: () => setRange((r) => extendRange(r, l, m.seq)),
        onCopyText: () => copy(textOf(m.col, target), "Text"),
        onCopyLink: () => copy(window.location.origin + chatTimelineUrl(code, { sources, msg: m.id }), "Link"),
        open: { label: "Open in single chat", onSelect: () => navigate(chatUrl(code, l, { v: c?.version, msg: m.seq })) },
        onOriginal: () => {
          onSelect(m);
          setOriginal((o) => ({ seq: m.seq, col: m.col, n: (o?.n ?? 0) + 1 }));
        },
      });
    },
  };

  const rangeCol = range ? columns.findIndex((c) => c.label === range.chat) : -1;
  const rangeBar =
    range && rangeCol >= 0 ? (
      <RangeBar
        chatName={range.chat}
        range={seqRange(range)}
        onNote={() => openDialog("note", rangeCol, seqRange(range))}
        onEvidence={() => openDialog("evidence", rangeCol, seqRange(range))}
        onCopy={() => copy(textOf(rangeCol, seqRange(range)), "Text")}
        onClear={() => setRange(null)}
      />
    ) : null;

  /** The right panel's notes section for a message. */
  const notesFor = (m: TimelineMessage) => {
    const chat = chats[m.col];
    if (!chat || chat.generation == null) return null;
    return (
      <MessageNotes
        chat={chat}
        notes={notes[m.col]}
        seq={m.seq}
        onAddNote={() => openDialog("note", m.col, { from: m.seq, to: m.seq })}
        onAddEvidence={() => openDialog("evidence", m.col, { from: m.seq, to: m.seq })}
      />
    );
  };

  return {
    extras,
    extend,
    messagesRef,
    rangeBar,
    notesFor,
    original,
    dialogs: <NoteDialogs dialog={dialog} onClose={() => setDialog(null)} />,
  };
}
