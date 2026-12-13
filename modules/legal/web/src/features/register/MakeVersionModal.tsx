import { UploadOutlined } from "@ant-design/icons";
import { Alert, Checkbox, Input, Modal, Select, Upload } from "antd";
import type { UploadFile } from "antd";
import { useEffect, useState } from "react";
import { addVersionFile, makeDraftVersion } from "./api";
import { uploadCourtFile } from "./courtFileUpload";
import type { RegisterDraft, RegisterFamilyDetail } from "./types";

interface Props {
  code: string;
  family: RegisterFamilyDetail;
  draft: RegisterDraft | null;
  onClose: () => void;
  onSaved: (updated: RegisterFamilyDetail) => void;
}

/** A draft becomes the document's next version, optionally with the stamped filed copy. */
export function MakeVersionModal({ code, family, draft, onClose, onSaved }: Props) {
  const [role, setRole] = useState("amended");
  const [title, setTitle] = useState("");
  const [filedOn, setFiledOn] = useState("");
  const [keepDraft, setKeepDraft] = useState(true);
  const [filed, setFiled] = useState<UploadFile[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const next = Math.max(0, ...family.versions.map((v) => v.version_number)) + 1;

  useEffect(() => {
    if (!draft) return;
    setRole("amended");
    setTitle(draft.title);
    setFiledOn("");
    setKeepDraft(true);
    setFiled([]);
    setError(null);
  }, [draft]);

  async function save() {
    if (!draft) return;
    setBusy(true);
    setError(null);
    try {
      let updated = await makeDraftVersion(code, family.id, draft.id, {
        role,
        display_label: title.trim() || draft.title,
        keep_draft: keepDraft,
        meaningful_date: filedOn || null,
        date_kind: filedOn ? "filed" : "unknown",
        status: filedOn ? "active" : "draft",
      });
      const stamped = filed[0]?.originFileObj as File | undefined;
      const made = updated.versions.find((v) => v.version_number === next);
      if (stamped && made) {
        const up = await uploadCourtFile(stamped, code, `${title.trim() || draft.title} (filed copy)`);
        updated = await addVersionFile(code, family.id, made.id, { evidence_label: up.label, kind: "filed_copy" });
      }
      onSaved(updated);
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={!!draft} onCancel={onClose} onOk={save} okText={`Make version ${next}`} confirmLoading={busy}
      title="Make this draft a version" width={500} destroyOnHidden>
      {draft && (
        <div className="reg-form-grid">
          {error && <Alert type="error" showIcon title={error} />}
          <div className="reg-draft-box">
            <strong>{draft.title}</strong>
            <div className="muted" style={{ fontSize: 12 }}>{draft.file.original_name}</div>
          </div>
          <div className="reg-form-row2">
            <div className="reg-field">
              <span className="reg-field-label">Becomes</span>
              <Select aria-label="Kind of version" value={role} onChange={setRole} options={[
                { value: "amended", label: `Version ${next} · Amended` },
                { value: "correction", label: `Version ${next} · Corrected` },
                { value: "supplement", label: `Version ${next} · Supplement` },
                { value: "proposed", label: `Version ${next} · Proposed` },
              ]} />
            </div>
            <div className="reg-field">
              <label className="reg-field-label" htmlFor="make-filed-on">Filed on (optional)</label>
              <Input id="make-filed-on" type="date" value={filedOn} onChange={(e) => setFiledOn(e.target.value)} />
            </div>
          </div>
          <div className="reg-field">
            <label className="reg-field-label" htmlFor="make-title">Title of this version</label>
            <Input id="make-title" value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} />
            <span className="muted" style={{ fontSize: 12 }}>
              As the newest version it names the document; “{family.display_label}” stays findable.
            </span>
          </div>
          <div className="reg-field">
            <span className="reg-field-label">Filed copy (optional now)</span>
            <Upload.Dragger maxCount={1} fileList={filed} beforeUpload={() => false}
              onChange={({ fileList }) => setFiled(fileList.slice(-1))}>
              <p style={{ margin: 4 }}>
                <UploadOutlined /> Drop the stamped PDF when you have it
              </p>
            </Upload.Dragger>
          </div>
          <Checkbox checked={keepDraft} onChange={(e) => setKeepDraft(e.target.checked)}>
            Keep the draft beside version {next}
          </Checkbox>
        </div>
      )}
    </Modal>
  );
}
