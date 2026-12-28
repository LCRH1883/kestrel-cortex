import { useQuery } from "@tanstack/react-query";
import { Alert, Spin } from "antd";
import { useRef, useState } from "react";
import type { PopItem } from "@caseorg/ui/popout/popOut";
import { usePopTitle } from "@caseorg/ui/popout/popOut";
import { draftsApi } from "../drafts/draftsApi";
import { NotePad, type NotePadHandle } from "../notes/NotePad";
import { notesApi } from "../notes/notesApi";
import "../drafts/drafts.css";
import "../notes/notes.css";
import "./popContents.css";

/** A note in a separate window: the same writing pad as the note window, saving as you type. */
export default function NotePop({ item }: { item: PopItem }) {
  const id = Number(item.id);
  const pad = useRef<NotePadHandle>(null);
  const [bar, setBar] = useState<HTMLElement | null>(null);
  const note = useQuery({
    queryKey: ["note-window", item.code, id, "apart"],
    queryFn: async () => {
      const [draft, row] = await Promise.all([draftsApi.get(item.code, id), notesApi.one(item.code, id)]);
      return { draft, row };
    },
    retry: false, staleTime: Infinity, gcTime: 0,
  });
  usePopTitle(note.data && { title: note.data.draft.title || "Note" });
  if (note.isPending) return <Spin className="note-window-msg" />;
  if (note.isError) return <div className="pop-pad"><Alert type="error" showIcon title="This note could not be opened." /></div>;
  return (
    <div className="note-window note-window-body">
      <span ref={setBar} className="note-bar pop-note-bar" />
      <NotePad handle={pad} bar={bar} small={false} code={item.code} initial={note.data.draft} notedAt={note.data.row.noted_at}
        links={note.data.row.links} onSavedAs={() => undefined} />
    </div>
  );
}
