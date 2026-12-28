import { Alert, Button, Input, Modal, Radio } from "antd";
import { useId, useState } from "react";
import { IMPORTANCE, type EvidenceFlag, type Importance } from "./evidenceFlags";
import { useSaveImportance } from "./useEvidenceFlags";

const options = Object.entries(IMPORTANCE).map(([value, label]) => ({ value, label }));

export function ClearImportanceDialog({ hasNote, busy, error, onCancel, onClear }: {
  hasNote: boolean;
  busy: boolean;
  error: Error | null;
  onCancel: () => void;
  onClear: () => void;
}) {
  return (
    <Modal open title="Clear importance?" okText="Clear importance"
      okButtonProps={{ danger: true }} confirmLoading={busy}
      cancelButtonProps={{ disabled: busy }} onCancel={() => { if (!busy) onCancel(); }} onOk={onClear}>
      <p>{hasNote ? "Clearing importance will also delete its note." : "Remove the saved importance rating?"}</p>
      {error && <Alert type="error" showIcon title={error.message} />}
    </Modal>
  );
}

export function SetImportanceDialog({ code, label, flag, onClose }: {
  code: string;
  label: string;
  flag?: EvidenceFlag;
  onClose: () => void;
}) {
  const [importance, setImportance] = useState<Importance>(flag?.importance ?? "important");
  const [initialNote] = useState(flag?.note ?? "");
  const [note, setNote] = useState(initialNote);
  const [confirmClear, setConfirmClear] = useState(false);
  const noteId = useId();
  const change = useSaveImportance(code, label, flag?.anchor_id ?? null, onClose);
  if (confirmClear) return (
    <ClearImportanceDialog hasNote={Boolean(flag?.note)} busy={change.busy} error={change.error}
      onCancel={() => { change.reset(); setConfirmClear(false); }}
      onClear={() => change.save({ importance: null })} />
  );
  return (
    <Modal open title="Set importance" okText="Save" confirmLoading={change.busy}
      cancelButtonProps={{ disabled: change.busy }}
      onCancel={() => { if (!change.busy) onClose(); }}
      onOk={() => change.save({ importance, note: note === initialNote ? undefined : note })}
      footer={(_, { CancelBtn, OkBtn }) => (
        <>
          {flag && <Button danger disabled={change.busy} onClick={() => { change.reset(); setConfirmClear(true); }}>
            Clear importance…
          </Button>}
          <CancelBtn />
          <OkBtn />
        </>
      )}>
      <div className="form-rows">
        <Radio.Group aria-label="Importance" options={options} value={importance} disabled={change.busy}
          onChange={(event) => setImportance(event.target.value)} />
        <label htmlFor={noteId}>Importance note (optional)</label>
        <Input.TextArea id={noteId} rows={4} maxLength={5000} disabled={change.busy} value={note}
          onChange={(event) => setNote(event.target.value)} />
        {change.error && <Alert type="error" showIcon title={change.error.message} />}
      </div>
    </Modal>
  );
}
