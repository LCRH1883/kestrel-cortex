import { ExportOutlined, FileTextOutlined, FormOutlined, InboxOutlined, LinkOutlined, PlusOutlined, SelectOutlined, UndoOutlined } from "@caseorg/ui/icons";
import { Alert, App, Button, Skeleton } from "antd";
import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { absoluteUrl, copyText, openInNewTab } from "@caseorg/ui/menus/copy";
import { useNoteWindow } from "@caseorg/ui/notes/noteWindow";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { ARCHIVE_CONFIRM, useSetArchived } from "../drafts/ArchiveControls";
import { ItemTable, type ItemColumn } from "../things/ItemTable";
import type { NoteRow } from "./notesApi";
import { inView, isView, linkedToAny, linkGroups, linkName, NOTE_VIEWS, noteDate } from "./noteWords";
import { useNotes } from "./useNotes";
import { OPEN_NEW } from "../settings/newWindow";
import "./notes.css";

/** Rows shown at first, and added by "Show more". */
const PAGE = 100;

/** Overview → Notes: every note of the case in one list, with its date, its opening words and what it is linked to. */
export function NotesPage() {
  const { code = "" } = useParams();
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const notes = useNoteWindow();
  const setArchived = useSetArchived(code);
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "", linked = params.getAll("linked");
  const viewParam = params.get("view"), view = isView(viewParam) ? viewParam : "all";
  const [typed, setTyped] = useState(q);
  const set = (change: (p: URLSearchParams) => void, replace = false) =>
    setParams((prev) => { const next = new URLSearchParams(prev); change(next); return next; }, { replace });
  useEffect(() => setTyped((t) => (t.trim() === q ? t : q)), [q]); // keep a space just typed
  useEffect(() => {
    if (typed.trim() === q) return;
    const timer = setTimeout(() => set((p) => { if (typed.trim()) p.set("q", typed.trim()); else p.delete("q"); }, true), 250);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [typed, q]);

  const list = useNotes(code, q);
  const all = list.data?.notes ?? [];
  const inTab = inView(all, view);
  const newest = linkedToAny(inTab, linked).sort((a, b) => Date.parse(noteDate(b)) - Date.parse(noteDate(a)));
  const tools = useListTools(newest, { Note: (n) => n.title, "Linked to": (n) => n.links.map(linkName).join(", "), Date: (n) => noteDate(n) }, "notes");
  const rows = tools.rows;
  const [limit, setLimit] = useState(PAGE);
  const open = (n: NoteRow) => navigate(n.url);
  const filtering = !!q || !!linked.length || rows.length !== inTab.length;

  const menu = (n: NoteRow) => [
    { key: "open", label: "Open", icon: <FileTextOutlined />, onSelect: () => open(n) },
    { key: "window", label: "Open in a window", icon: <SelectOutlined />, onSelect: () => notes?.openNote(code, n.id) },
    { key: "tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => openInNewTab(n.url) },
    { key: "copy", label: "Copy link", icon: <LinkOutlined />, onSelect: () => copyText(message, absoluteUrl(n.url), "Link") },
    n.archived_at
      ? { key: "restore", label: "Restore to list", icon: <UndoOutlined />, disabled: n.restricted, onSelect: () => setArchived.mutate({ id: n.id, archived: false }) }
      : { key: "archive", label: "Archive…", icon: <InboxOutlined />, disabled: n.restricted,
          onSelect: () => void modal.confirm({ title: ARCHIVE_CONFIRM.title, content: ARCHIVE_CONFIRM.description, okText: ARCHIVE_CONFIRM.okText,
            onOk: () => setArchived.mutateAsync({ id: n.id, archived: true }).catch(() => undefined) }) },
  ];

  const columns: ItemColumn<NoteRow>[] = [
    {
      key: "links", title: "Linked to", width: 380, from: 720,
      render: (n) => n.links[0] ? (
        <span className="note-cell-links" title={n.links.map((l) => `${l.group}: ${linkName(l)}`).join("\n")}>
          <RefLink to={n.links[0].url}>
            {n.links[0].reference && n.links[0].reference !== n.links[0].title ? <><span className="id">{n.links[0].reference}</span> {n.links[0].title}</> : n.links[0].title}
          </RefLink>
          {n.links.length > 1 && <span className="muted">+{n.links.length - 1} more</span>}
        </span>
      ) : <span className="muted">Not linked</span>,
    },
    { key: "date", title: tools.heading("Date"), width: 170, from: 480, render: (n) => <span className="num">{formatDateTime(noteDate(n))}</span> },
  ];
  const add = <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => notes?.newNote({ code })}>New note</Button>;
  const live = list.data && !q ? inView(all, "all").length : undefined;

  return (
    <Workspace id="notes-list">
      <PageHeader title="Notes" sub={live !== undefined && `${live} in this case`} actions={add} />
      <PageTabs>
        <ViewTabs label="Note views" controls="notes-table" active={view}
          tabs={NOTE_VIEWS.map((v) => ({ ...v, count: list.data ? inView(all, v.key).length : undefined }))}
          onSelect={(key) => set((p) => { if (key === "all") p.delete("view"); else p.set("view", key); })} />
      </PageTabs>
      <FilterBar label="Note filters"
        search={{ value: typed, onChange: setTyped, label: "Search notes", placeholder: "Search titles and text" }}
        fields={[{ key: "linked", label: "Linked to", options: linkGroups(inTab) }]} value={{ linked }}
        onChange={(next) => set((p) => { p.delete("linked"); for (const g of next.linked ?? []) p.append("linked", g); })}
        onClearAll={() => { setTyped(""); tools.clearFilters(); set((p) => { p.delete("q"); p.delete("linked"); }); }}
        trailing={<>
          {filtering && <span className="muted num" role="status">{rows.length} of {inTab.length}</span>}
          {tools.controls}
        </>} />
      <div className="it-scroll" id="notes-table">
        {list.isPending ? <div className="panel-pad"><Skeleton active /></div> : list.isError ? (
          <div className="panel-pad">
            <Alert type="error" showIcon title="The notes could not be loaded." action={<Button size="small" onClick={() => void list.refetch()}>Try again</Button>} />
          </div>
        ) : rows.length ? (
          <>
            <ItemTable label="Notes" nameTitle={tools.heading("Note")} rows={rows.slice(0, limit)} rowKey={(n) => String(n.id)} columns={columns}
              name={(n) => n.title} menuName={(n) => n.title} menu={menu} onOpen={open}
              sub={(n) => n.restricted ? "Read-only: one of its sources is not permitted here." : n.snippet} />
            {rows.length > limit && (
              <div className="panel-pad"><Button onClick={() => setLimit((n) => n + PAGE)}>Show {Math.min(PAGE, rows.length - limit)} more</Button></div>
            )}
          </>
        ) : filtering ? <p className="panel-hint">No notes match.</p> : view === "archived" ? <p className="panel-hint">No archived notes.</p> : (
          <EmptyState icon={<FormOutlined />} title="No notes yet">
            Write one here, or press Note on any screen to start one linked to what is open.
          </EmptyState>
        )}
      </div>
    </Workspace>
  );
}
