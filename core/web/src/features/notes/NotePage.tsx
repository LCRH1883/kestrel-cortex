import { ArrowLeftOutlined, FontSizeOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button } from "antd";
import { useCallback, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Workspace, type PanelTab } from "@caseorg/ui/shell/Workspace";
import { DraftEditor } from "../drafts/DraftEditor";
import { SlotProvider, SlotTarget, type RightTab } from "../drafts/panelSlots";
import { NoteDate } from "./NoteDate";
import { NoteLinks } from "./NoteLinks";
import { notesApi, notesKey, type NoteRow } from "./notesApi";
import { noteDate } from "./noteWords";
import "../drafts/drafts.css";
import "./notes.css";

/** One note as a full page: its title and text, its links at the foot, and history and details at the right (closed at first). */
export function NotePage() {
  const { code = "", draftId } = useParams();
  const id = Number(draftId);
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState("details");
  const [reveal, setReveal] = useState(0);
  const [formatting, setFormatting] = useState(false);
  const one = useQuery({ queryKey: [...notesKey(code), "one", id], queryFn: () => notesApi.one(code, id), retry: false });
  const openTab = useCallback((name: RightTab) => { setTab(name === "history" ? "history" : "details"); setReveal((n) => n + 1); }, []);

  const change = useCallback(async (work: Promise<NoteRow>, what: string) => {
    try {
      queryClient.setQueryData([...notesKey(code), "one", id], await work);
      void queryClient.invalidateQueries({ queryKey: [...notesKey(code), "list"] });
      void queryClient.invalidateQueries({ queryKey: ["record-links", code] });
    } catch (err) {
      message.error(`${what}: ${err instanceof Error ? err.message : String(err)}`);
      void queryClient.invalidateQueries({ queryKey: notesKey(code) });
    }
  }, [code, id, message, queryClient]);
  const linkFromText = useCallback((url: string) => {
    void notesApi.about(code, { path: url }).then(({ record }) =>
      record && change(notesApi.link(code, id, record.key), "Could not link the note"), () => undefined);
  }, [change, code, id]);

  const row = one.data;
  const tabs: PanelTab[] = [
    { key: "details", label: "Details", children: (
      <><SlotTarget name="details" empty="Loading…" /><SlotTarget name="sources" empty="" /><SlotTarget name="outline" empty="" /></>
    ) },
    { key: "history", label: "History", children: <SlotTarget name="history" empty="Loading…" /> },
  ];
  const back = <Link to={`/c/${encodeURIComponent(code)}/notes`} className="note-back"><ArrowLeftOutlined aria-hidden /> Notes</Link>;
  const date = row && (
    <NoteDate value={noteDate(row)} chosen={!!row.noted_at} readOnly={row.restricted}
      onChange={(next) => void change(notesApi.setDate(code, id, next), "Could not change the date")} />
  );
  const foot = (
    <div className="note-foot note-page-foot">
      {!!row?.links.length && <span className="muted">Linked to</span>}
      {row ? <NoteLinks code={code} noteId={id} links={row.links} readOnly={row.restricted} max={4}
        onAdd={(l) => void change(notesApi.link(code, id, l.key), "Could not link the note")}
        onRemove={(l) => void change(notesApi.unlink(code, id, l.key), "Could not remove the link")} />
        : one.isError && <span className="muted">The links could not be loaded.</span>}
      {row && !row.restricted && (
        <Button size="small" type="text" className="note-format" icon={<FontSizeOutlined aria-hidden />} aria-expanded={formatting}
          title="Show the formatting buttons" onMouseDown={(e) => e.preventDefault()} onClick={() => setFormatting((f) => !f)}>Format</Button>
      )}
    </div>
  );
  return (
    <SlotProvider openTab={openTab}>
      <Workspace id="note" defaultCollapsed={{ right: true }} reveal={{ right: reveal || undefined }}
        right={{ label: "Note details", tabs, activeTab: tab, onTabChange: setTab }}>
        <DraftEditor key={`${code}:${id}`} code={code} draftId={id} note={{ onReference: linkFromText, back, date, formatting, foot }} />
      </Workspace>
    </SlotProvider>
  );
}
