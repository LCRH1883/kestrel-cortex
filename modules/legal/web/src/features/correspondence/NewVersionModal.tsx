import { UploadOutlined } from "@caseorg/ui/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Modal, Radio, Select } from "antd";
import { useEffect, useRef, useState } from "react";
import {
  addCorrespondenceVersion, uploadCorrespondenceVersion, VERSION_STAGE_OPTIONS, type CaseCorrespondenceEntry, type CorrespondenceVersion,
} from "./api";
import { today } from "./requestsApi";

type Stage = CorrespondenceVersion["stage"];

/** A new version of a letter: the text on the screen, or a file (the signed PDF or an edited Word copy). */
export function NewVersionModal({ code, entry, from, text, onClose, onSaved }: {
  code: string;
  entry: CaseCorrespondenceEntry;
  /** Open, starting with this source. */
  from?: "text" | "file";
  text: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { message } = AntApp.useApp();
  const picker = useRef<HTMLInputElement>(null);
  const [source, setSource] = useState<"text" | "file">("text");
  const [stage, setStage] = useState<Stage>("draft");
  const [day, setDay] = useState("");
  const [note, setNote] = useState("");
  const [file, setFile] = useState<File>();
  const save = useMutation({
    mutationFn: () => source === "text"
      ? addCorrespondenceVersion(code, entry.id, { stage, body_snapshot: text, dated_on: day || null, summary: note.trim() })
      : uploadCorrespondenceVersion(code, entry.id, file!, { stage, dated_on: day, summary: note.trim() }),
    onSuccess: () => {
      onSaved();
      message.success(source === "file" ? "File added as a new version" : "Saved a new version");
      onClose();
    },
  });
  useEffect(() => {
    if (!from) return;
    setSource(from);
    setStage(from === "text" ? "draft" : "signed");
    setDay(today());
    setNote("");
    setFile(undefined);
    save.reset();
  }, [from]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <Modal title={`Version ${entry.versions.length + 1}`} open={!!from} onCancel={onClose} okText="Save version" confirmLoading={save.isPending}
      okButtonProps={{ disabled: source === "file" && !file }} onOk={() => save.mutate()}>
      <div className="letter-form">
        {save.error && <Alert type="error" showIcon title={save.error.message} />}
        <Radio.Group value={source} onChange={(e) => {
          setSource(e.target.value);
          setStage(e.target.value === "text" ? "draft" : "signed");
        }} options={[
          { value: "file", label: "A file: signed PDF or edited Word copy" }, { value: "text", label: "The letter text on this screen" },
        ]} />
        {source === "file" && (
          <div className="letter-line">
            <Button icon={<UploadOutlined />} onClick={() => picker.current?.click()}>{file ? "Choose another file…" : "Choose a file…"}</Button>
            {file && <span>{file.name}</span>}
            <input ref={picker} type="file" hidden onChange={(e) => {
              setFile(e.target.files?.[0]);
              e.target.value = "";
            }} />
          </div>
        )}
        <div className="letter-form-row">
          <label className="letter-field"><span>Stage</span>
            <Select aria-label="Stage of the new version" value={stage} onChange={setStage} options={[...VERSION_STAGE_OPTIONS]} />
          </label>
          <label className="letter-field"><span>Date on the letter</span>
            <Input aria-label="Date on the letter" type="date" value={day} onChange={(e) => setDay(e.target.value)} />
          </label>
        </div>
        <label className="letter-field"><span>Version note (optional)</span>
          <Input aria-label="Version note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
      </div>
    </Modal>
  );
}
