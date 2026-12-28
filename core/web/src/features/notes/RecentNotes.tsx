import { FormOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import { Link } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useNoteWindow } from "@caseorg/ui/notes/noteWindow";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { inView, noteDate } from "./noteWords";
import { useNotes } from "./useNotes";
import "./notes.css";

/** The notes edited last, for the case's Home, with a way to write one and to the full list. */
export function RecentNotes({ code }: { code: string }) {
  const list = useNotes(code);
  const window = useNoteWindow();
  const live = inView(list.data?.notes ?? [], "all");
  return (
    <>
      {list.isError ? <p className="muted">The notes could not be loaded.</p>
        : list.data && !live.length ? <p className="muted">No notes yet.</p> : (
          <ul className="notes-recent">
            {live.slice(0, 4).map((n) => (
              <li key={n.id}>
                <RefLink to={n.url} onClick={(e) => {
                  if (!window || e.metaKey || e.ctrlKey || e.shiftKey) return;
                  e.preventDefault();
                  window.openNote(code, n.id);
                }}>{n.title}</RefLink>
                <span className="num">{formatDateTime(noteDate(n))}</span>
              </li>
            ))}
          </ul>
        )}
      <div className="notes-recent-actions">
        <Button size="small" icon={<FormOutlined aria-hidden />} onClick={() => window?.newNote({ code })}>New note</Button>
        {!!live.length && <Link to={`/c/${encodeURIComponent(code)}/notes`}>All notes ({live.length})</Link>}
      </div>
    </>
  );
}
