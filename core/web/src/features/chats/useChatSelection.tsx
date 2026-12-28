import { App as AntApp } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { useMessageLinks } from "./MessageLinks";
import { ExhibitPdfModal } from "./exhibits/ExhibitPdfModal";
import type { ExhibitTarget } from "./exhibits/exhibit";
import { localTime, plural } from "./format";
import { CourtMarkDialogs, useChatMarks, type CourtDialog } from "./marks/CourtMarks";
import { markedCount, withCourtMarks } from "./marks/marks";
import { useChatNotes, type NoteChat, type SeqRange } from "./notes/api";
import { useChatEvidenceActions } from "./notes/ChatEvidenceActions";
import { NoteDialogs, type NoteDialog, type NoteKind } from "./notes/NoteDialogs";
import { inRange, messageLine, RangeBar, seqRange, type MsgRange } from "./notes/messageMenu";
import { canAnnotateChat } from "./notes/selectionActions";
import { isPrivateLabel } from "./privateColumns";
import type { ChatDetail, ChatMessage } from "./types";

/**
 * The run of messages being selected in the open chat, its notes and marks, and what can be done with it: the bar over
 * the messages and the dialogs it opens. Everything is reset with the timeline (`timelineKey`).
 */
export function useChatSelection({ code, label, d, generation, timelineKey, readOnly, layer }: {
  code: string;
  label: string;
  d?: ChatDetail;
  generation: number | null | undefined;
  timelineKey: string;
  readOnly: boolean;
  /** The translation layer on screen, offered to an exhibit PDF. */
  layer?: number;
}) {
  const { message, modal } = AntApp.useApp();
  const evidenceActions = useChatEvidenceActions();
  const noteChat = useMemo<NoteChat | null>(
    () => (d && generation != null ? { code, label: d.label, version: d.version, generation } : null),
    [code, d?.label, d?.version, generation], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const canAnnotate = canAnnotateChat(noteChat, readOnly, isPrivateLabel(label));
  const notes = useChatNotes(noteChat);
  const messageLinks = useMessageLinks(noteChat, notes);
  // Runs of messages marked not for court: the tag on each message, and the two menu actions.
  const courtMarks = useChatMarks(noteChat);
  const markIndex = useMemo(() => withCourtMarks(notes.index, courtMarks), [notes.index, courtMarks]);
  const [courtDialog, setCourtDialog] = useState<CourtDialog>(null);
  const [exhibit, setExhibit] = useState<ExhibitTarget | null>(null);
  const court = (r: SeqRange) =>
    canAnnotate && noteChat
      ? {
          marked: markedCount(courtMarks, r),
          onMark: () => setCourtDialog({ kind: "mark", chat: noteChat, range: r }),
          onRemove: () => setCourtDialog({ kind: "unmark", chat: noteChat, range: r, data: courtMarks }),
        }
      : undefined;
  const [range, setRange] = useState<MsgRange | null>(null);
  useEffect(() => setRange(null), [timelineKey]);

  const dialogScope = useMemo(() => ({ timelineKey, canAnnotate }), [timelineKey, canAnnotate]);
  const [dialog, setDialog] = useState<{ scope: typeof dialogScope; value: NoteDialog } | null>(null);
  const activeScope = useRef(dialogScope);
  activeScope.current = dialogScope;
  const rowsRef = useRef<ChatMessage[]>([]);
  const readRange = async (r: SeqRange) => {
    if (!noteChat || r.to - r.from >= 500) throw new Error("Choose up to 500 messages.");
    const { version, generation } = noteChat;
    const size = r.to - r.from + 1;
    const page = await api<{ generation: number; messages: ChatMessage[] }>(
      `proceedings/${code}/chats/${encodeURIComponent(label)}/messages?v=${version}&gen=${generation}&after=${r.from - 1}&limit=${size}`,
    );
    if (page.generation !== generation || page.messages.length !== size || page.messages.some((m, i) => m.seq !== r.from + i))
      throw new Error("Could not read the entire selection.");
    const loaded = new Set(rowsRef.current.map(m => m.seq));
    const hidden = page.messages.filter(m => !loaded.has(m.seq)).length;
    if (hidden) {
      const proceed = await modal.confirm({
        title: `The selection includes ${plural(hidden, "message")} outside the loaded results`,
        content: <div className="quote chat-note-quote">{textOf(page.messages)}</div>,
        okText: `Use all ${size} messages`,
      });
      if (!proceed) return null;
    }
    return page.messages;
  };
  const textOf = (rows: ChatMessage[]) => rows
      .map((m) => messageLine(m, localTime(m)))
      .join("\n");
  const copy = (text: string, what: string) =>
    navigator.clipboard.writeText(text).then(
      () => message.success(`${what} copied`),
      () => message.error(`Could not copy the ${what.toLowerCase()}`),
    );
  const copyRange = (r: SeqRange) => readRange(r).then(rows => { if (rows) copy(textOf(rows), "Text"); }).catch(e => message.error(e.message));
  const openDialog = async (kind: NoteKind, r: SeqRange) => {
    if (!canAnnotate || !noteChat) return;
    const rows = await readRange(r).catch(e => { message.error(e.message); return null; });
    if (!rows || activeScope.current !== dialogScope) return;
    setDialog({
      scope: dialogScope,
      value: {
        kind,
        target: {
          chat: noteChat,
          range: r,
          preview: textOf(rows),
          title: d?.title,
          timezone: d?.parse?.settings?.timezone ?? d?.timezone,
          first: rows[0],
        },
      },
    });
  };


  const exhibitOf = (r: SeqRange) => d && setExhibit({
    kind: "run", chat: { label: d.label, version: d.version, title: d.title }, generation, ...r,
  });
  const evidenceFor = (r: SeqRange) => (canAnnotate ? evidenceActions((kind) => openDialog(kind, r)) : undefined);
  const bar = range && d && (
    <RangeBar
      chatName={d.label}
      range={seqRange(range)}
      onNote={canAnnotate ? () => openDialog("note", seqRange(range)) : undefined}
      onTag={canAnnotate ? () => openDialog("tag", seqRange(range)) : undefined}
      evidenceActions={evidenceFor(seqRange(range))}
      onCourt={court(seqRange(range))?.onMark}
      onExhibit={canAnnotate ? () => exhibitOf(seqRange(range)) : undefined}
      onCopy={() => copyRange(seqRange(range))}
      onClear={() => setRange(null)}
    />
  );
  const dialogs = <>
    <NoteDialogs dialog={canAnnotate && dialog?.scope === dialogScope ? dialog.value : null} onClose={() => setDialog(null)} />
    <CourtMarkDialogs dialog={canAnnotate ? courtDialog : null} onClose={() => setCourtDialog(null)} />
    {canAnnotate && exhibit && (
      <ExhibitPdfModal code={code} target={exhibit} layers={layer != null ? { [exhibit.kind === "run" ? exhibit.chat.label : ""]: layer } : undefined}
        onClose={() => setExhibit(null)} />
    )}
  </>;
  return {
    noteChat, canAnnotate, notes, messageLinks, markIndex, court, range, setRange, rowsRef, copy, copyRange, openDialog, exhibitOf,
    evidenceFor, bar, dialogs, isSelected: (seq: number) => inRange(range, label, seq),
  };
}
