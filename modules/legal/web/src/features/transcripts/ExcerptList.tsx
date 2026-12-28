import { DeleteOutlined, EditOutlined, LockOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Input, Select } from "antd";
import { useState } from "react";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { excerptsApi, refreshExcerpts, type Excerpt, type Transcript } from "./api";

/** The transcript's excerpts for court: lines, whose they are, the note and the claims. Imported ones are read-only. */
export function ExcerptList({ code, transcript, rows, onGo }: {
  code: string; transcript: Transcript; rows: Excerpt[]; onGo: (range: string) => void;
}) {
  const qc = useQueryClient();
  const { message, modal } = AntApp.useApp();
  const [editing, setEditing] = useState<number | null>(null);
  const claims = useQuery({ queryKey: ["claims", code], queryFn: () => api<ClaimRow[]>(`proceedings/${encodeURIComponent(code)}/claims`) });
  const refresh = () => refreshExcerpts(qc, code, transcript.id);
  const remove = (e: Excerpt) => modal.confirm({
    title: "Delete this excerpt?", content: e.cite, okText: "Delete", okButtonProps: { danger: true },
    onOk: async () => {
      try {
        await excerptsApi.remove(code, e.id);
        refresh();
      } catch (err) {
        message.error((err as Error).message);
      }
    },
  });

  return (
    <div>
      {rows.length === 0 && <p className="muted">No excerpts yet. Select lines in the transcript and choose Add to excerpts for court.</p>}
      {rows.map((e) => (
        <div key={e.id} className="tr-item">
          <div className="tr-item-top">
            <button type="button" className="tr-ref id" onClick={() => onGo(e.range)}>{e.range}</button>
            {e.side === "ours" ? <StatusChip>Ours</StatusChip> : <StatusChip><LockOutlined aria-hidden /> Theirs</StatusChip>}
            <span className="tr-gap" />
            <MoreMenu label={`More actions for ${e.range}`} items={[
              { key: "edit", label: "Edit", icon: <EditOutlined />, disabled: e.imported, reason: "Imported excerpts are read-only",
                onSelect: () => setEditing(e.id) },
              { key: "delete", label: "Delete", icon: <DeleteOutlined />, danger: true, onSelect: () => remove(e) },
            ]} />
          </div>
          {editing === e.id ? (
            <ExcerptEdit code={code} excerpt={e} claims={claims.data ?? []} onDone={() => { setEditing(null); refresh(); }} />
          ) : (
            <>
              {e.note && <div>{e.note}</div>}
              {e.issues.map((i) => <div key={i.local_id} className="tr-note"><span className="id">{i.local_id}</span> {i.title}</div>)}
              {e.imported ? <div className="tr-note">Imported, read only</div>
                : !e.issues.length && <div className="tr-note">No claim yet</div>}
            </>
          )}
        </div>
      ))}
      <p className="tr-note">CSV columns: from_page, from_line, to_page, to_line, memo, issues. Imported rows are theirs and read-only.</p>
    </div>
  );
}

function ExcerptEdit({ code, excerpt, claims, onDone }: {
  code: string; excerpt: Excerpt; claims: ClaimRow[]; onDone: () => void;
}) {
  const { message } = AntApp.useApp();
  const [range, setRange] = useState(excerpt.range);
  const [note, setNote] = useState(excerpt.note);
  const [issues, setIssues] = useState(excerpt.issues.map((i) => i.local_id));
  const save = async () => {
    try {
      await excerptsApi.update(code, excerpt.id, { range, note, issues });
      onDone();
    } catch (err) {
      message.error((err as Error).message);
    }
  };
  return (
    <div className="tr-edit">
      <Input size="small" aria-label="Lines" value={range} onChange={(e) => setRange(e.target.value)} />
      <Select size="small" mode="multiple" aria-label="Claims this excerpt is for" placeholder="Claims this excerpt is for" value={issues} onChange={setIssues}
        options={claims.map((c) => ({ value: c.local_id, label: `${c.local_id} ${c.title}` }))} />
      <Input.TextArea aria-label="Note" placeholder="Note" autoSize value={note} onChange={(e) => setNote(e.target.value)} />
      <div className="tr-actions">
        <Button size="small" type="primary" onClick={save}>Save</Button>
        <Button size="small" onClick={onDone}>Cancel</Button>
      </div>
    </div>
  );
}
