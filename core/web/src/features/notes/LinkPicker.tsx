import { useQuery } from "@tanstack/react-query";
import { Input, Select } from "antd";
import { useEffect, useState } from "react";
import { notesApi, type NoteLink } from "./notesApi";
import { linkName, sameLinks } from "./noteWords";
import { useScreenRecord } from "./useScreenRecord";

interface Props {
  code: string;
  noteId: number;
  links: NoteLink[];
  onAdd: (link: NoteLink) => void;
  onRemove: (link: NoteLink) => void;
}

/** Everything about a note's links in one place: what is linked (and take it off), what is on screen, and any record. */
export function LinkPicker({ code, noteId, links, onAdd, onRemove }: Props) {
  const [kind, setKind] = useState("evidence");
  const [input, setInput] = useState("");
  const [term, setTerm] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setTerm(input.trim()), 220);
    return () => clearTimeout(timer);
  }, [input]);
  const found = useQuery({
    queryKey: ["note-targets", code, kind, term],
    queryFn: () => notesApi.targets(code, kind, term),
    placeholderData: (before) => before,
    gcTime: 0,
  });
  const waiting = found.isPending || found.isPlaceholderData || input.trim() !== term;
  const kinds = Object.entries(found.data?.kinds ?? { evidence: "Evidence" });
  const here = useScreenRecord(code)?.record;
  const onScreen = here && here.key !== `draft:${noteId}` && !sameLinks(links, here.key) ? here : null;
  const options = (found.data?.options ?? []).filter((o) => !sameLinks(links, o.key));

  const row = (l: NoteLink, act: string, onClick?: () => void) => (
    <button key={l.key} type="button" className="note-picker-row" disabled={!onClick} onClick={onClick}
      aria-label={onClick ? `${act} ${linkName(l)}` : undefined}>
      <span className="note-picker-name" title={linkName(l)}>{linkName(l)}</span>
      <span className="note-picker-act">{act}</span>
    </button>
  );
  return (
    <div className="note-picker">
      {!!links.length && (
        <section aria-label="Linked">
          <h4>Linked</h4>
          {links.map((l) => (l.manual === false ? row(l, "Quoted in the note") : row(l, "Remove", () => onRemove(l))))}
        </section>
      )}
      {onScreen && <section aria-label="On screen now"><h4>On screen now</h4>{row(onScreen, "Link", () => onAdd(onScreen))}</section>}
      <section aria-label="Find a record">
        <div className="note-picker-search">
          <Select aria-label="Kind of record" value={kind} onChange={(k) => { setKind(k); setInput(""); }}
            options={kinds.map(([value, label]) => ({ value, label }))} popupMatchSelectWidth={false} />
          <Input autoFocus allowClear aria-label="Find a record" placeholder="Name or reference" value={input} maxLength={150}
            onChange={(e) => setInput(e.target.value)} />
        </div>
        <div className="note-picker-list" aria-busy={waiting}>
          {found.isError ? <p role="alert">The records could not be loaded.</p>
            : waiting ? <p role="status">Finding records…</p>
            : !options.length ? <p role="status">{term ? `Nothing else matches “${term}”.` : "Nothing else to link here."}</p>
            : options.map((o) => row(o, "Link", () => onAdd(o)))}
          {found.data?.options.length === 30 && <p>The first 30. Type to narrow the list.</p>}
        </div>
      </section>
    </div>
  );
}
