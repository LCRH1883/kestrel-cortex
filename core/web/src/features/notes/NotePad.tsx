import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, Space } from "antd";
import { createPortal } from "react-dom";
import { useCallback, useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { clearLocal, draftsApi, newKey, readLocal, writeLocal, type DraftDetail, type LocalCopy, type SaveOutcome } from "../drafts/draftsApi";
import { RichNoteEditor, type RichNoteEditorHandle } from "../drafts/RichNoteEditor";
import { DraftNotice } from "../drafts/draftNotice";
import { SaveStatus } from "../drafts/SaveStatus";
import { useDraftSaving } from "../drafts/useDraftSaving";
import { NoteDate } from "./NoteDate";
import { NoteLinks } from "./NoteLinks";
import { notesApi, notesKey, type NoteLink } from "./notesApi";
import { sameLinks, titleFrom } from "./noteWords";

export interface NotePadHandle {
  /** Save what is typed. False when it could not be saved (the text is then kept in this browser). */
  settle: () => Promise<boolean>;
  /** Put a clickable reference to a record in the text, and link the note to it. */
  putInText: (record: NoteLink, url: string) => void;
}

/** A note that does not exist yet: the first save makes it, so closing an empty one leaves nothing behind. */
export function blankNote(): DraftDetail {
  const at = new Date().toISOString();
  return { id: 0, title: "", content: "", format: "markdown", kind: "note", created_at: at, read_only: false,
    revision: { number: 0, created_at: at } } as unknown as DraftDetail;
}

interface Props {
  code: string;
  initial: DraftDetail;
  notedAt: string | null;
  links: NoteLink[];
  onSavedAs: (id: number) => void;
  handle: Ref<NotePadHandle>;
  /** The window's title bar, which shows the note's date and whether it is saved; its title when shrunk. */
  bar: HTMLElement | null;
  small: boolean;
}

/** One note in the note window: its title, rich text that saves itself, and at the foot what it is linked to. */
export function NotePad({ code, initial, notedAt: startDate, links: startLinks, onSavedAs, handle, bar, small }: Props) {
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const editor = useRef<RichNoteEditorHandle>(null);
  const [id, setId] = useState(initial.id);
  const idRef = useRef(initial.id);
  const textRef = useRef(initial.content);
  const titleRef = useRef(initial.title);
  const [title, setTitle] = useState(initial.title);
  const [links, setLinks] = useState(startLinks);
  const linksRef = useRef(startLinks);
  const [notedAt, setNotedAt] = useState(startDate);
  const dateRef = useRef(startDate);
  const [owner] = useState(newKey);
  // One key for the life of a new note: however often its first save is tried, the server makes one note.
  const createKey = useRef(newKey());
  const changing = useRef(0); // links or a date on their way to the server
  const [formatting, setFormatting] = useState(false);
  const readOnly = initial.read_only;
  const [recovery, setRecovery] = useState<LocalCopy | null>(() => {
    const local = readOnly ? null : readLocal(code, initial.id);
    return local && (local.text !== initial.content || local.title !== initial.title) ? local : null;
  });

  const changedLinks = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: notesKey(code) });
    void queryClient.invalidateQueries({ queryKey: ["record-links", code] });
  }, [code, queryClient]);
  const failed = (what: string) => (err: unknown) =>
    void message.error(`${what}: ${err instanceof Error ? err.message : String(err)}`);

  function showLinks(next: NoteLink[]) {
    linksRef.current = next;
    setLinks(next);
  }
  function showDate(next: string | null) {
    dateRef.current = next;
    setNotedAt(next);
  }
  /** Send a change of links or date; what the server answers with is shown after it, not before. */
  async function send<T>(work: Promise<T>): Promise<T> {
    changing.current++;
    try { return await work; } finally { changing.current--; }
  }

  // Links and the date can also be changed from the linked record, or on the note's own page.
  const row = useQuery({ queryKey: [...notesKey(code), "one", id], queryFn: () => notesApi.one(code, id), enabled: id > 0, retry: false });
  useEffect(() => {
    if (!row.data || changing.current) return;
    showLinks(row.data.links);
    showDate(row.data.noted_at);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [row.dataUpdatedAt]);

  /** The first save: make the note, then catch up with links and a date chosen while it was being made. */
  async function create(content: string, name: string): Promise<SaveOutcome> {
    let sent = linksRef.current.map((l) => l.key);
    const date = dateRef.current;
    const made = await notesApi.create(code, { title: name, content, links: sent, noted_at: date, idempotency_key: createKey.current });
    idRef.current = made.id;
    // An earlier try did reach the server and only its answer was lost: go on from what that one saved.
    if (made.replayed) {
      saving.setBase(1);
      sent = (await notesApi.one(code, made.id).catch(() => null))?.links.filter((l) => l.manual).map((l) => l.key) ?? [];
    }
    setId(made.id);
    onSavedAs(made.id);
    const now = linksRef.current.map((l) => l.key);
    const late = [
      ...now.filter((k) => !sent.includes(k)).map((k) => notesApi.link(code, made.id, k)),
      ...sent.filter((k) => !now.includes(k)).map((k) => notesApi.unlink(code, made.id, k)),
      ...(dateRef.current !== date || (made.replayed && date) ? [notesApi.setDate(code, made.id, dateRef.current)] : []),
    ];
    if (late.length) await send(Promise.all(late)).catch(failed("The note is saved, but not every link"));
    if (made.not_linked.length) message.warning("The note is saved, but a record it was linked to is no longer available.");
    changedLinks();
    if (made.replayed && (made.content !== content || made.title !== name))
      return draftsApi.save(code, made.id, { content, title: name, parent_revision: 1, idempotency_key: newKey() });
    return { kind: "saved", draft: made };
  }

  const { state, saving, makeMineLatest } = useDraftSaving<string>(code, initial, {
    current: () => ({ value: textRef.current, title: titleRef.current }),
    capture: async (edit) => String(edit.value),
    submit: async (content, typed, parent_revision, idempotency_key) => {
      const name = typed.trim() || titleFrom(content) || "Untitled note";
      if (!idRef.current) return create(content, name);
      return draftsApi.save(code, idRef.current, { content, title: name, parent_revision, idempotency_key });
    },
    clear: () => { clearLocal(code, 0, owner); clearLocal(code, idRef.current, owner); },
    onSaved: () => {},
  });

  const stateRef = useRef(state);
  stateRef.current = state;
  /** Keep a copy in this browser until the server has the text. */
  const keep = useCallback(() => {
    if (!saving.busy()) return;
    writeLocal(code, idRef.current, { text: textRef.current, title: titleRef.current, base: saving.base, at: Date.now(), owner,
      note: idRef.current ? undefined : { key: createKey.current, links: linksRef.current, noted_at: dateRef.current } });
  }, [code, owner, saving]);
  const schedule = useCallback(() => { saving.changed(); keep(); }, [keep, saving]);
  const onText = useCallback((text: string) => { textRef.current = text; schedule(); }, [schedule]);

  // Ready to write as soon as it opens.
  useEffect(() => {
    if (!readOnly && !recovery) editor.current?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useImperativeHandle(handle, () => ({
    async settle() {
      const until = Date.now() + 6000;
      while (saving.busy()) {
        if (saving.unchangedConflict()) return true; // the server holds this text in the note's history
        if (Date.now() > until) return false;
        void saving.save();
        await new Promise((resolve) => setTimeout(resolve, stateRef.current.kind === "failed" ? 1000 : 80));
      }
      return true;
    },
    putInText(record, url) {
      if (readOnly) return;
      if (recovery) return void message.info("First choose whether to restore the unsaved text.");
      editor.current?.insertLink(record.reference || record.title, url);
      add(record);
    },
  }));

  function add(link: NoteLink) {
    if (sameLinks(linksRef.current, link.key)) return;
    showLinks([...linksRef.current, { ...link, manual: true }]);
    if (!idRef.current) keep();
    else
      send(notesApi.link(code, idRef.current, link.key)).then(changedLinks, (err) => {
        showLinks(linksRef.current.filter((l) => l.key !== link.key));
        failed("Could not link the note")(err);
      });
  }
  function remove(link: NoteLink) {
    showLinks(linksRef.current.filter((l) => l.key !== link.key));
    if (!idRef.current) keep();
    else
      send(notesApi.unlink(code, idRef.current, link.key)).then(changedLinks, (err) => {
        showLinks([...linksRef.current, link]);
        failed("Could not remove the link")(err);
      });
  }
  function setDate(next: string | null) {
    const before = dateRef.current;
    showDate(next);
    if (!idRef.current) keep();
    else
      send(notesApi.setDate(code, idRef.current, next)).then((saved) => { showDate(saved.noted_at); changedLinks(); }, (err) => {
        showDate(before);
        failed("Could not change the date")(err);
      });
  }
  /** A record put in the text is one the note is about: link it too. */
  const linkFromText = useCallback((url: string) => {
    notesApi.about(code, { path: url }).then(({ record }) => record && add(record), () => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [code]);

  function restore(copy: LocalCopy) {
    clearLocal(code, initial.id, copy.owner);
    saving.setBase(copy.base); // written on an older version: it is kept beside the current one, never over it
    if (!initial.id && copy.note) {
      // The links and date it was written with, not those of the record this window was opened on.
      createKey.current = copy.note.key;
      showLinks(copy.note.links);
      showDate(copy.note.noted_at);
    }
    titleRef.current = copy.title;
    setTitle(copy.title);
    setRecovery(null);
    editor.current?.setText(copy.text);
    onText(copy.text);
  }

  return (
    <div className="note-pad">
      {bar && createPortal(small ? <strong className="note-bar-title">{title || "New note"}</strong> : (
        <>
          <NoteDate value={notedAt ?? initial.created_at} chosen={!!notedAt} readOnly={readOnly} onChange={setDate} />
          <span className="note-bar-status">{readOnly ? <span className="muted">Read-only</span>
            // A problem is said in full under the title instead.
            : (id > 0 || state.kind !== "clean") && state.kind !== "failed" && state.kind !== "conflict" && <SaveStatus state={state} quiet />}</span>
        </>
      ), bar)}
      <Input aria-label="Note title" className="note-title" variant="borderless" placeholder="Title" maxLength={300} value={title}
        disabled={readOnly || !!recovery}
        onChange={(e) => { setTitle(e.target.value); titleRef.current = e.target.value; schedule(); }} />
      {readOnly && <Alert type="info" banner title="This note cannot be changed while one of its sources is not permitted here." />}
      {state.kind === "failed" && (
        <Alert type="error" banner showIcon title="This note is not saved. Its text is kept on this computer."
          action={<Button size="small" onClick={() => void saving.save()}>Try again</Button>} />
      )}
      {recovery && (
        <Alert type="warning" banner showIcon title={`Text from ${formatDateTime(recovery.at)} was not saved. It was kept on this computer.`}
          action={<Space>
            <Button size="small" type="primary" onClick={() => restore(recovery)}>Restore it</Button>
            <Button size="small" onClick={() => { clearLocal(code, initial.id, recovery.owner); setRecovery(null); }}>Discard</Button>
          </Space>} />
      )}
      {state.kind === "conflict" && (
        <Alert type="error" banner showIcon title="This note was changed somewhere else."
          description="Your text is kept in the note's history. Make it the current text, or open the full page to compare."
          action={<Button size="small" onClick={() => makeMineLatest(state.conflict.head_revision)}>Use mine</Button>} />
      )}
      {id > 0 && <DraftNotice code={code} id={id} />}
      <div className="note-pad-body" inert={!!recovery}>
        <RichNoteEditor ref={editor} compact toolbar={formatting} code={code} draftId={id} title={title || "Note"} initial={initial.content}
          onChange={onText} onReference={linkFromText} label="Text of the note" readOnly={readOnly} />
      </div>
      <div className="note-foot">
        <NoteLinks code={code} noteId={id} links={links} readOnly={readOnly} max={1} onAdd={add} onRemove={remove} />
        {!readOnly && (
          <Button size="small" type="text" className="note-format" aria-expanded={formatting} title="Show the formatting buttons"
            onMouseDown={(e) => e.preventDefault()} onClick={() => setFormatting((f) => !f)}>Format</Button>
        )}
      </div>
    </div>
  );
}
