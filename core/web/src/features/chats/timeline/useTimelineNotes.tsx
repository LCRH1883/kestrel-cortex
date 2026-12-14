import { MessageLinks, useColumnLinks } from "../MessageLinks";
import { App as AntApp } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { chatUrl } from "@caseorg/ui/links/urls";
import { CourtMarkDialogs, useManyChatMarks, type CourtDialog } from "../marks/CourtMarks";
import { markedCount, withCourtMarks } from "../marks/marks";
import { useManyChatNotes, type NoteChat, type SeqRange } from "../notes/api";
import { MessageNotes } from "../notes/MessageNotes";
import { NoteDialogs, type NoteDialog, type NoteKind } from "../notes/NoteDialogs";
import { extendRange, inRange, messageLine, messageMenuItems, RangeBar, seqRange, type MsgRange } from "../notes/messageMenu";
import type { MessageExtras } from "./GridRows";
import { withTranslationLine } from "./layerChoice";
import { withTranscriptLines } from "./voiceNotes";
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
  const links = useColumnLinks(chats, notes);
  // Runs of messages marked not for court, per column: the tag on each message and the two menu actions.
  const courtMarks = useManyChatMarks(chats);
  const markIndex = useMemo(() => notes.map((n, i) => withCourtMarks(n.index, courtMarks[i])), [notes, courtMarks]);
  const [courtDialog, setCourtDialog] = useState<CourtDialog>(null);
  const court = (col: number, r: SeqRange) => {
    const chat = chats[col];
    if (chat?.generation == null) return undefined;
    return {
      marked: markedCount(courtMarks[col], r),
      onMark: () => complete(col, r) && setCourtDialog({ kind: "mark", chat, range: r }),
      onRemove: () => complete(col, r) && setCourtDialog({ kind: "unmark", chat, range: r, data: courtMarks[col] }),
    };
  };
  const [range, setRange] = useState<MsgRange | null>(null);
  const key = JSON.stringify([code, sources, columns.map(c => [c.version, c.generation, c.offset_seconds])]);
  useEffect(() => setRange(null), [key]);
  const [dialog, setDialog] = useState<NoteDialog>(null);
  const [original, setOriginal] = useState<{ seq: number; n: number; col: number }>();
  const messagesRef = useRef<TimelineMessage[]>([]);

  const label = (m: TimelineMessage) => columns[m.col]?.label ?? String(m.col);
  // `translated`: for copying, each message is followed by the translation shown under it, labelled in words.
  const complete = (col: number, r: SeqRange) => {
    const seqs = new Set(messagesRef.current.filter(m => m.col === col && m.seq >= r.from && m.seq <= r.to).map(m => m.seq));
    if (seqs.size === r.to - r.from + 1) return true;
    message.warning("This range includes unloaded or untimed messages. Open it in single chat to use the entire range.");
    return false;
  };
  const textOf = (col: number, r: SeqRange, translated = false) =>
    messagesRef.current
      .filter((m) => m.col === col && m.seq >= r.from && m.seq <= r.to)
      .sort((a, b) => a.seq - b.seq)
      .map((m) => {
        const line = messageLine(m, clock(Date.parse(m.at), tz));
        return translated ? withTranscriptLines(withTranslationLine(line, m.translation), m.transcripts) : line;
      })
      .join("\n");
  const copy = (text: string, what: string) =>
    navigator.clipboard.writeText(text).then(
      () => message.success(`${what} copied`),
      () => message.error(`Could not copy the ${what.toLowerCase()}`),
    );
  const openDialog = (kind: NoteKind, col: number, r: SeqRange) => {
    const chat = chats[col];
    if (chat?.generation == null || !complete(col, r)) return;
    const first = messagesRef.current
      .filter((m) => m.col === col && m.seq >= r.from && m.seq <= r.to && m.sent_local)
      .sort((a, b) => a.seq - b.seq)[0];
    const c = columns[col];
    setDialog({ kind, target: { chat, range: r, preview: textOf(col, r), title: c?.title, timezone: c?.timezone, first } });
  };
  const selectedMsg = selected ? messagesRef.current.find((m) => m.id === selected) : undefined;
  const extend = (m: TimelineMessage) =>
    setRange((r) => extendRange(r, label(m), m.seq, selectedMsg ? { chat: label(selectedMsg), seq: selectedMsg.seq } : undefined));

  const extras: MessageExtras = {
    links: m => <MessageLinks code={code} seq={m.seq} links={links[m.col]?.get(m.seq)} />,
    marks: (m) => markIndex[m.col]?.get(m.seq),
    ranged: (m) => inRange(range, label(m), m.seq),
    menu: (m) => {
      const l = label(m);
      const c = columns[m.col];
      const target = inRange(range, l, m.seq) ? seqRange(range!) : { from: m.seq, to: m.seq };
      return messageMenuItems({
        target,
        canExtend: range?.chat === l,
        onNote: () => openDialog("note", m.col, target),
        onTag: () => openDialog("tag", m.col, target),
        onEvidence: () => openDialog("evidence", m.col, target),
        onEvent: () => openDialog("event", m.col, target),
        court: court(m.col, target),
        onStart: () => setRange({ chat: l, start: m.seq, end: m.seq }),
        onExtend: () => setRange((r) => extendRange(r, l, m.seq)),
        onCopyText: () => complete(m.col, target) && copy(textOf(m.col, target, true), "Text"),
        onCopyLink: () => copy(window.location.origin + chatUrl(code, l, { v: c.version, gen: c.generation ?? undefined, msg: m.seq }), "Link"),
        open: { label: "Open in single chat", onSelect: () => navigate(chatUrl(code, l, { v: c?.version, gen: c?.generation ?? undefined, msg: m.seq })) },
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
        onTag={() => openDialog("tag", rangeCol, seqRange(range))}
        onEvidence={() => openDialog("evidence", rangeCol, seqRange(range))}
        onEvent={() => openDialog("event", rangeCol, seqRange(range))}
        onCourt={court(rangeCol, seqRange(range))?.onMark}
        onCopy={() => complete(rangeCol, seqRange(range)) && copy(textOf(rangeCol, seqRange(range), true), "Text")}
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
        onAddTag={() => openDialog("tag", m.col, { from: m.seq, to: m.seq })}
        onAddEvidence={() => openDialog("evidence", m.col, { from: m.seq, to: m.seq })}
        onAddEvent={() => openDialog("event", m.col, { from: m.seq, to: m.seq })}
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
    dialogs: (
      <>
        <NoteDialogs dialog={dialog} onClose={() => setDialog(null)} />
        <CourtMarkDialogs dialog={courtDialog} onClose={() => setCourtDialog(null)} />
      </>
    ),
  };
}
