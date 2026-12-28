import { DownOutlined, FlagFilled, FlagOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Dropdown, Input, Modal, Space, type MenuProps } from "antd";
import { useId, useRef, useState } from "react";
import { IMPORTANCE, removesFlagNote, toggledImportance, type Importance } from "./evidenceFlags";
import { ClearImportanceDialog } from "./SetImportanceDialog";
import { useEvidenceFlagBatch, useSaveImportance } from "./useEvidenceFlags";
import "./evidence.css";

type Props = {
  code: string;
  label: string;
  anchorId?: number | null;
};

/** A standalone control for the reader. */
export function ImportanceControl({ code, label, anchorId = null }: Props) {
  return <ImportanceButtons key={JSON.stringify([code, label, anchorId])} code={code} label={label} anchorId={anchorId} />;
}

function ImportanceButtons({ code, label, anchorId }: Props & { anchorId: number | null }) {
  const batch = useEvidenceFlagBatch(code, { label, kind: anchorId === null ? "file" : "passage" });
  const flag = batch.data?.find((row) => row.anchor_id === anchorId);
  const ready = batch.isSuccess;
  const current = flag?.importance ?? null;
  const subject = anchorId === null ? label : `passage in ${label}`;
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const noteId = useId();
  const change = useSaveImportance(code, label, anchorId, (patch) => {
    if (patch.note !== undefined) setNote(null);
    if (patch.importance === null) setConfirmClear(false);
  });
  const { busy } = change;
  const canChange = ready && !busy;
  function save(importance: Importance | null, editedNote?: string) {
    if (ready) change.save({ importance, note: editedNote });
  }
  function requestChange(importance: Importance | null) {
    if (!canChange) return;
    if (removesFlagNote(importance, flag?.note)) {
      change.reset();
      setConfirmClear(true);
    } else {
      save(importance);
    }
  }
  const ratings: MenuProps["items"] = (Object.keys(IMPORTANCE) as Importance[]).map((rating) => ({
    key: rating,
    role: "menuitemradio",
    "aria-checked": rating === current,
    label: IMPORTANCE[rating],
  }));
  const items: MenuProps["items"] = [
    ...ratings,
    { type: "divider" },
    { key: "note", label: flag?.note ? "Edit importance note…" : "Add importance note…" },
    ...(current ? [{ key: "clear", label: "Clear importance" }] : []),
  ];
  return (
    <span className="ev-importance" onClick={(event) => event.stopPropagation()}
      onKeyDown={(event) => {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") event.stopPropagation();
      }}>
      <Space.Compact>
        <Button size="small" aria-label={`Importance for ${subject}`} aria-pressed={current !== null}
          aria-description={current ? IMPORTANCE[current] : "Sets importance to Important"}
          aria-disabled={!canChange} disabled={!ready} loading={busy && note === null}
          title={current ? "Clear importance" : "Mark as Important"}
          icon={current ? <FlagFilled aria-hidden /> : <FlagOutlined aria-hidden />}
          onClick={() => requestChange(toggledImportance(current))}>
          {current ? IMPORTANCE[current] : "Mark as Important"}
        </Button>
        <Dropdown autoFocus trigger={["click"]} disabled={!canChange} open={open}
          onOpenChange={setOpen} menu={{
            items, selectable: true, selectedKeys: current ? [current] : [],
            onClick: ({ key, domEvent }) => {
              domEvent.stopPropagation();
              setOpen(false);
              trigger.current?.focus();
              if (key === "note") {
                change.reset();
                setNote(flag?.note ?? "");
              } else {
                requestChange(key === "clear" ? null : key as Importance);
              }
            },
          }}>
          <Button ref={trigger} size="small" icon={<DownOutlined aria-hidden />}
            disabled={!ready} aria-disabled={!canChange}
            aria-label={`Importance options for ${subject}`} aria-haspopup="menu" aria-expanded={open} />
        </Dropdown>
      </Space.Compact>
      {batch.isError && (
        <Button type="link" size="small" onClick={() => void batch.refetch()}>Retry loading importance</Button>
      )}
      {note === null && !confirmClear && change.error && <span role="alert">{change.error.message}</span>}
      {confirmClear && (
        <ClearImportanceDialog hasNote={Boolean(flag?.note)} busy={busy} error={change.error}
          onCancel={() => { change.reset(); setConfirmClear(false); }}
          onClear={() => save(null)} />
      )}
      {note !== null && (
        <Modal open title={flag?.note ? "Edit importance note" : "Add importance note"}
          okText="Save" confirmLoading={busy} cancelButtonProps={{ disabled: busy }}
          onCancel={() => { if (!busy) { change.reset(); setNote(null); } }}
          onOk={() => save(current ?? "important", note)}>
          <label htmlFor={noteId}>Importance note (optional)</label>
          <Input.TextArea id={noteId} autoFocus rows={4} maxLength={5000} disabled={busy} value={note}
            onChange={(event) => setNote(event.target.value)} />
          {change.error && <Alert type="error" showIcon title={change.error.message} />}
        </Modal>
      )}
    </span>
  );
}
