import { PlusOutlined } from "@caseorg/ui/icons";
import { Button, Popover } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { LinkPicker } from "./LinkPicker";
import type { NoteLink } from "./notesApi";
import { linkName } from "./noteWords";

interface Props {
  code: string;
  noteId: number;
  links: NoteLink[];
  readOnly?: boolean;
  /** How many records to name before "+3 more". */
  max: number;
  onAdd: (link: NoteLink) => void;
  onRemove: (link: NoteLink) => void;
}

/** One quiet line under a note's text: the records it is linked to (a click opens one) and a way to change them. */
export function NoteLinks({ code, noteId, links, readOnly, max, onAdd, onRemove }: Props) {
  const [open, setOpen] = useState(false);
  const more = links.length - max;
  const names = (list: NoteLink[]) => list.map((l) => `${l.group}: ${linkName(l)}`).join("\n");
  return (
    <div className="note-links" role="group" aria-label="Linked records">
      {!!links.length && (
        <ul>
          {links.slice(0, max).map((l) => (
            <li key={l.key}><RefLink to={l.url} className="note-link" title={`${l.group}: ${linkName(l)}`}>{linkName(l)}</RefLink></li>
          ))}
        </ul>
      )}
      {readOnly ? more > 0 && <span className="muted" title={names(links.slice(max))}>+{more} more</span> : (
        <Popover trigger="click" open={open} onOpenChange={setOpen} placement="topLeft" destroyOnHidden
          content={<div onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setOpen(false); } }}>
            <LinkPicker code={code} noteId={noteId} links={links} onAdd={onAdd} onRemove={onRemove} />
          </div>}>
          {/* Both open the same small panel: all the links, adding one, taking one off. */}
          <span className="note-links-more">
            {more > 0 && <Button size="small" type="text" aria-label={`${more} more linked records`}>+{more} more</Button>}
            <Button size="small" type="text" icon={<PlusOutlined aria-hidden />}>{links.length ? "Link" : "Link to a record"}</Button>
          </span>
        </Popover>
      )}
    </div>
  );
}
