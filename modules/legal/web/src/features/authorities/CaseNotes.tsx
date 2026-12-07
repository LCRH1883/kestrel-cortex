import { DeleteOutlined, EditOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Input, Popconfirm, Tooltip, type GetRef } from "antd";
import { useEffect, useRef, useState } from "react";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { addCaseNote, deleteCaseNote, updateCaseNote, type AuthorityDetail, type AuthorityNoteOut } from "./types";
import { formatDate, formatDateTime } from "@caseorg/ui/time/zoneTime";

/** Notes on an authority that belong to this proceeding only (strategy never leaks between cases). */
export function CaseNotes({
  code,
  authority,
  focusNew,
  onFocused,
}: {
  code: string;
  authority: AuthorityDetail;
  /** Put the cursor in the new-note box (from "Add note…" in the list's context menu). */
  focusNew?: boolean;
  onFocused?: () => void;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [draft, setDraft] = useState("");
  const [editId, setEditId] = useState<number | null>(null);
  const [editText, setEditText] = useState("");
  const newNote = useRef<GetRef<typeof Input.TextArea>>(null);

  useEffect(() => {
    if (!focusNew) return;
    const el = newNote.current?.resizableTextArea?.textArea;
    el?.scrollIntoView({ block: "center" });
    el?.focus({ preventScroll: true });
    onFocused?.();
  }, [focusNew, onFocused]);

  function saved(a: AuthorityDetail) {
    qc.setQueryData(["authority", code, authority.id], a);
    qc.invalidateQueries({ queryKey: ["authorities", code] });
  }
  const onError = (e: Error) => message.error(e.message);

  const add = useMutation({
    mutationFn: (body: string) => addCaseNote(code, authority.id, body),
    onSuccess: (a) => {
      saved(a);
      setDraft("");
    },
    onError,
  });
  const edit = useMutation({
    mutationFn: ({ id, body }: { id: number; body: string }) => updateCaseNote(code, id, body),
    onSuccess: (a) => {
      saved(a);
      setEditId(null);
    },
    onError,
  });
  const remove = useMutation({
    mutationFn: (id: number) => deleteCaseNote(code, id),
    onSuccess: (a) => {
      saved(a);
      message.success("Note deleted");
    },
    onError,
  });

  function startEdit(n: AuthorityNoteOut) {
    setEditId(n.id);
    setEditText(n.body);
  }

  const notes = authority.case_notes ?? [];
  return (
    <PanelSection title="Notes for this case" count={notes.length}>
      <div className="au-sub">
        Only visible in <span className="mono">{code}</span>
      </div>
      {notes.length === 0 && <p className="u5-hint" style={{ margin: "4px 0", padding: 0 }}>No notes for {code} yet.</p>}
      {notes.map((n) => (
        <div key={n.id} className="au-note">
          <div className="au-note-head">
            <span>{n.author}</span>
            <span className="num muted" title={n.updated_at !== n.created_at ? `Edited ${formatDateTime(n.updated_at)}` : undefined}>
              {formatDate(n.created_at)}
              {n.updated_at.slice(0, 19) !== n.created_at.slice(0, 19) && " · edited"}
            </span>
            {editId !== n.id && (
              <span className="au-note-actions">
                <Tooltip title="Edit note">
                  <Button size="small" type="text" aria-label="Edit note" icon={<EditOutlined />} onClick={() => startEdit(n)} />
                </Tooltip>
                <Popconfirm
                  title="Delete this note?"
                  placement="topRight"
                  okText="Delete"
                  okButtonProps={{ danger: true }}
                  onConfirm={() => remove.mutate(n.id)}
                >
                  {/* No Tooltip here: it would sit over the confirm buttons. */}
                  <Button size="small" type="text" danger aria-label="Delete note" title="Delete note" icon={<DeleteOutlined />} />
                </Popconfirm>
              </span>
            )}
          </div>
          {editId === n.id ? (
            <div className="au-note-edit">
              <Input.TextArea
                aria-label="Edit note"
                autoSize={{ minRows: 2, maxRows: 10 }}
                maxLength={20000}
                value={editText}
                onChange={(e) => setEditText(e.target.value)}
              />
              <div className="u5-form-actions">
                <Button
                  size="small"
                  type="primary"
                  disabled={!editText.trim()}
                  loading={edit.isPending}
                  onClick={() => edit.mutate({ id: n.id, body: editText.trim() })}
                >
                  Save
                </Button>
                <Button size="small" onClick={() => setEditId(null)}>
                  Cancel
                </Button>
              </div>
            </div>
          ) : (
            <div className="au-text">{n.body}</div>
          )}
        </div>
      ))}
      <div className="au-note-edit">
        <Input.TextArea
          ref={newNote}
          aria-label={`New note for ${code}`}
          placeholder={`A note only ${code} will see`}
          autoSize={{ minRows: 2, maxRows: 10 }}
          maxLength={20000}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <div className="u5-form-actions">
          <Button size="small" disabled={!draft.trim()} loading={add.isPending} onClick={() => add.mutate(draft.trim())}>
            Add note
          </Button>
        </div>
      </div>
    </PanelSection>
  );
}
