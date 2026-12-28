import { ExpandAltOutlined, ExportOutlined, FileTextOutlined, LinkOutlined, PlusOutlined, SwapOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Spin } from "antd";
import { useContext, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { FloatWindow } from "@caseorg/ui/popout/FloatWindow";
import { PopOutContext } from "@caseorg/ui/popout/popOut";
import { draftsApi } from "../drafts/draftsApi";
import { blankNote, NotePad, type NotePadHandle } from "./NotePad";
import { notesApi, type NoteRow } from "./notesApi";
import { withoutTitle } from "./noteWords";
import { useScreenRecord } from "./useScreenRecord";
import "../drafts/drafts.css";
import "./notes.css";

export type NoteTarget = { code: string; id?: number; source?: string; path?: string; seq: number };
const PLACE = "caseorg:note-window";

/**
 * The note window: a floating window (FloatWindow) over any screen, that stays open while you read and move around.
 */
export function NoteWindow({ target, pad, onNew, onOpen, onClose }: {
  target: NoteTarget;
  pad: RefObject<NotePadHandle | null>;
  onNew: () => void;
  onOpen: (id: number) => void;
  onClose: () => void;
}) {
  const { code } = target;
  const navigate = useNavigate();
  const { modal, message } = App.useApp();
  const pop = useContext(PopOutContext);
  const [small, setSmall] = useState(false);
  const [savedId, setSavedId] = useState(target.id);
  const [bar, setBar] = useState<HTMLElement | null>(null);
  const [tab, setTab] = useState<HTMLElement | null>(null);
  const here = useScreenRecord(code);

  useEffect(() => { setSmall(false); setSavedId(target.id); }, [target.seq, target.id]);

  const note = useQuery({
    queryKey: ["note-window", code, target.id, target.seq],
    queryFn: async () => {
      const [draft, row] = await Promise.all([draftsApi.get(code, target.id!), notesApi.one(code, target.id!)]);
      return { draft: withoutTitle(draft), row };
    },
    enabled: !!target.id, retry: false, staleTime: Infinity, gcTime: 0,
  });
  const about = useQuery({
    queryKey: ["note-window", code, "new", target.seq],
    queryFn: async () => {
      const at = target.source ? { source: target.source } : target.path ? { path: target.path } : null;
      // A record that cannot be looked up must never stop someone writing a note.
      return at ? notesApi.about(code, at).catch(() => ({ record: null, notes: [] as NoteRow[] })) : { record: null, notes: [] };
    },
    enabled: !target.id, retry: false, staleTime: Infinity, gcTime: 0,
  });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const blank = useMemo(blankNote, [target.seq]);

  async function close() {
    if (await (pad.current?.settle() ?? true)) return onClose();
    modal.confirm({
      title: "This note is not saved yet",
      content: "Its text is kept on this computer and offered again when you next open the note.",
      okText: "Close anyway", cancelText: "Keep writing", onOk: onClose,
    });
  }
  async function fullPage() {
    if (!(await pad.current?.settle())) return void message.warning("The note is not saved yet. Try again in a moment.");
    if (!savedRef.current) return void message.info("Write something first.");
    navigate(`/c/${encodeURIComponent(code)}/notes/${savedRef.current}`);
    onClose();
  }
  const savedRef = useRef(savedId);
  savedRef.current = savedId;

  // The same note opened as a page: one place to write it, so the window gives way once its text is saved.
  const queryClient = useQueryClient();
  const { pathname } = useLocation();
  const onItsPage = !!savedId && pathname === `/c/${encodeURIComponent(code)}/notes/${savedId}`;
  useEffect(() => {
    if (!onItsPage) return;
    void (async () => {
      if (!(await (pad.current?.settle() ?? true))) return;
      void queryClient.invalidateQueries({ queryKey: ["draft", code, savedId] });
      onClose();
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onItsPage]);

  async function apart() {
    if (!(await pad.current?.settle())) return void message.warning("The note is not saved yet. Try again in a moment.");
    if (!savedRef.current) return void message.info("Write something first.");
    if (await pop?.openApart({ kind: "note", code, id: String(savedRef.current) })) onClose();
  }

  const others = (target.id ? [] : (about.data?.notes ?? [])).filter((n) => n.id !== savedId).slice(0, 5);
  const menu = (move: { label: string; go: () => void }): ContextMenuItem[] => [
    { key: "new", label: "New note", icon: <PlusOutlined />, onSelect: onNew },
    { key: "page", label: "Open as a full page", icon: <ExpandAltOutlined />, onSelect: () => void fullPage() },
    ...(pop ? [{ key: "apart", label: "Open in a separate window", icon: <ExportOutlined />, onSelect: () => void apart() }] : []),
    ...(here && here.record.key !== `draft:${savedId}` && !note.data?.draft.read_only ? [{ key: "put", icon: <LinkOutlined />,
      label: `Put ${here.record.reference || here.record.title} in the text`, onSelect: () => pad.current?.putInText(here.record, here.path) }] : []),
    // The same as dragging it, for anyone who cannot drag.
    { key: "move", label: move.label, icon: <SwapOutlined />, onSelect: move.go },
    ...(others.length ? [{ type: "divider" as const }, ...others.map((n) => ({
      key: `note-${n.id}`, label: `Open “${n.title}”`, icon: <FileTextOutlined />, onSelect: () => onOpen(n.id) }))] : []),
  ];
  return (
    <FloatWindow label={savedId ? "Note" : "New note"} what="note" place={PLACE} front={target.seq} small={small} onSmall={setSmall}
      onClose={() => void close()}
      onEscape={(e) => {
        // Only when nothing inside (a menu, a picker) used the key. The text editor marks every Escape as used.
        if (!e.defaultPrevented || (e.target as HTMLElement).closest(".ProseMirror")) void close();
      }}
      bar={<span ref={setBar} className="note-bar" />} tab={<><FileTextOutlined /><span ref={setTab} className="note-bar" /></>}
      buttons={(move) => <MoreMenu label="More for this note" items={menu(move)} />}>
      <div className="note-window note-window-body">
        {(target.id ? note : about).isError ? <p role="alert" className="note-window-msg">This note could not be opened.</p>
          : target.id ? (note.data
            ? <NotePad key={target.seq} handle={pad} bar={small ? tab : bar} small={small} code={code} initial={note.data.draft} notedAt={note.data.row.noted_at} links={note.data.row.links} onSavedAs={setSavedId} />
            : <Spin className="note-window-msg" />)
          : about.data ? <NotePad key={target.seq} handle={pad} bar={small ? tab : bar} small={small} code={code} initial={blank} notedAt={null}
              links={about.data.record ? [{ ...about.data.record, manual: true }] : []} onSavedAs={setSavedId} />
          : <Spin className="note-window-msg" />}
      </div>
    </FloatWindow>
  );
}
