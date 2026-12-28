import { useEffect, useRef, useState } from "react";
import { useQueries } from "@tanstack/react-query";
import { ManageLinks, connectionQuery } from "./ManageLinks";
import { Button, Popover } from "antd";
import { FormOutlined, LinkOutlined } from "@caseorg/ui/icons";
import { useNoteWindow } from "@caseorg/ui/notes/noteWindow";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import "./recordLinks.css";

export type Destination = { group: string; url: string; title: string; reference?: string };
export const personLink = (code: string, id: number, title: string): Destination => ({
  group: "People", url: `/c/${code}/people?person=${id}`, title,
});
export const evidenceLink = (code: string, label: string, title: string): Destination => ({
  group: "Evidence", url: evidenceUrl(code, label), title: title || "Evidence document", reference: label,
});
type Props = {
  code: string;
  source?: string;
  links?: Destination[];
  /** Load only on opening. Labels must already be visible to the caller. */
  labels?: string[];
  badge?: string;
  name?: string;
};
/** A note opens in the note window, beside the record; ⌘-click still opens its page. */
const noteAt = (url: string) => Number(/\/notes\/(\d+)$/.exec(url)?.[1]) || null;

function Card({ code, source, links = [], labels = [], manage, done }: Props & { manage: () => void; done: () => void }) {
  const notes = useNoteWindow();
  const keys = source ? [source] : [...new Set(labels.map(label => `evidence:${label}`))];
  const results = useQueries({ queries: keys.map(key => connectionQuery(code, key)) });
  const active = source ? results[0]?.data?.source.url : undefined;
  const grouped = new Map<string, Map<string, Destination>>();
  for (const dest of [...links, ...results.flatMap(r => r.data?.links ?? [])]) {
    if (dest.url === active) continue;
    if (!grouped.has(dest.group)) grouped.set(dest.group, new Map());
    grouped.get(dest.group)!.set(dest.url, dest);
  }
  const loading = results.some(r => r.isPending);
  const failed = results.some(r => r.isError);
  return <>
    <div className="record-links-card">
      {[...grouped].map(([group, records]) => <section key={group}>
        <strong>{group}</strong>
        {[...records.values()].map(d => <RefLink key={d.url} to={d.url} onClick={notes && noteAt(d.url) ? e => {
          if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
          e.preventDefault();
          notes.openNote(code, noteAt(d.url)!);
          done();
        } : undefined}>
          {d.title || "Open record"}{d.reference && <small>{d.reference}</small>}
        </RefLink>)}
      </section>)}
      {loading && <span role="status">Finding links…</span>}
      {failed && <span role="alert">Some links are unavailable.</span>}
      {!loading && !failed && !grouped.size && <span>No linked records yet.</span>}
    </div>
    {source && active && <Button size="small" type="link" className="record-manage" onClick={manage}>Manage links</Button>}
    {source && notes && !source.startsWith("draft:") && <Button size="small" type="link" className="record-manage" icon={<FormOutlined aria-hidden />}
      onClick={() => { done(); notes.newNote({ code, source }); }}>New note</Button>}
  </>;
}

export function RecordLinks(props: Props) {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const narrow = open && window.matchMedia("(max-width: 680px)").matches;
  useEffect(() => {
    if (!open) return;
    const dismiss = (event: Event) => {
      const node = event.target as Node;
      if (!button.current?.contains(node) && !panel.current?.contains(node)) setOpen(false);
    };
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
    };
  }, [open]);
  const close = () => {
    button.current?.focus({ preventScroll: true });
    setOpen(false);
  };
  return <span className="record-links" onClick={e => e.stopPropagation()} onKeyDown={e => {
    e.stopPropagation();
    if (editing) return;
    if (e.key === "Escape" && open) {
      e.preventDefault();
      close();
    } else if (open && (e.key === "Tab" || e.key === "ArrowDown" || e.key === "Enter")) {
      const controls = panel.current?.querySelectorAll<HTMLElement>("a, button");
      if (e.target === button.current && !e.shiftKey && controls?.length) {
        e.preventDefault();
        controls[0].focus();
      } else if (e.key === "Tab" && controls?.length &&
        (e.shiftKey ? e.target === controls[0] : e.target === controls[controls.length - 1])) {
        if (e.shiftKey) e.preventDefault();
        close();
      }
    }
  }}>
    <Popover trigger="hover" mouseLeaveDelay={0.28} placement={narrow ? "bottom" : "right"}
      open={open} onOpenChange={value => {
        if (!value && panel.current?.contains(document.activeElement)) return;
        setOpen(value && !editing);
      }} destroyOnHidden title="Linked records"
      content={open ? <div ref={panel}>
        <Card {...props} manage={() => { setOpen(false); setEditing(true); }} done={() => setOpen(false)} />
      </div> : null}>
      <button ref={button} type="button" onFocus={() => setOpen(true)} onClick={() => setOpen(true)}
        aria-expanded={open} aria-label={props.name ?? "Show linked records"}>
        <LinkOutlined aria-hidden />{props.badge}
      </button>
    </Popover>
    {editing && props.source && <ManageLinks key={props.source} code={props.code} source={props.source} close={() => setEditing(false)} />}
  </span>;
}
