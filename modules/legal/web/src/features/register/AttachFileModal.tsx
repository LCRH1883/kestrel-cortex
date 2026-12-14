import { UploadOutlined } from "@ant-design/icons";
import { Alert, Input, Modal, Select, Upload } from "antd";
import type { UploadFile } from "antd";
import { useEffect, useState } from "react";
import { addDraft, addVersionFile } from "./api";
import { uploadCourtFile } from "./courtFileUpload";
import type { RegisterFamilyDetail, RegisterVersion } from "./types";

const FILE_KINDS = [
  { value: "filed_copy", label: "Filed copy" },
  { value: "stamped_copy", label: "Registry-stamped copy" },
  { value: "word_source", label: "Word source" },
  { value: "blackline", label: "Changes marked (blackline)" },
  { value: "exhibit", label: "Exhibit or schedule" },
  { value: "other", label: "Other" },
];

export type AttachTarget = { kind: "draft"; besideVersionId: number | null } | { kind: "file"; version: RegisterVersion };

interface Props {
  code: string;
  family: RegisterFamilyDetail;
  target: AttachTarget | null;
  onClose: () => void;
  onSaved: (updated: RegisterFamilyDetail) => void;
}

/** Keep a draft with the document, or add another file (Word source, blackline, stamped copy…) to a version. */
export function AttachFileModal({ code, family, target, onClose, onSaved }: Props) {
  const [files, setFiles] = useState<UploadFile[]>([]);
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState("word_source");
  const [beside, setBeside] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const isDraft = target?.kind === "draft";

  useEffect(() => {
    if (!target) return;
    setFiles([]);
    setError(null);
    setKind("word_source");
    setTitle(family.display_label);
    setBeside(target.kind === "draft" ? target.besideVersionId : null);
  }, [target, family.display_label]);

  async function save() {
    const file = files[0]?.originFileObj as File | undefined;
    if (!target || !file) {
      setError("Choose a file.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const label = isDraft ? `${title.trim() || family.display_label} (draft)` : `${family.display_label}: ${file.name}`;
      const up = await uploadCourtFile(file, code, label);
      const updated =
        target.kind === "draft"
          ? await addDraft(code, family.id, { evidence_label: up.label, title: title.trim(), beside_version_id: beside })
          : await addVersionFile(code, family.id, target.version.id, { evidence_label: up.label, kind });
      onSaved(updated);
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const heading = !target
    ? ""
    : target.kind === "draft"
      ? "Add a draft"
      : `Add a file to version ${target.version.version_number}`;

  return (
    <Modal open={!!target} onCancel={onClose} onOk={save} okText={isDraft ? "Keep draft" : "Add file"}
      confirmLoading={busy} title={heading} width={480} destroyOnHidden>
      <div className="reg-form-grid">
        {error && <Alert type="error" showIcon title={error} />}
        {isDraft ? (
          <>
            <div className="reg-field">
              <label className="reg-field-label" htmlFor="draft-title">Title</label>
              <Input id="draft-title" value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} />
            </div>
            <div className="reg-field">
              <span className="reg-field-label">Keep it beside</span>
              <Select
                aria-label="Keep it beside"
                value={beside ?? 0}
                onChange={(v: number) => setBeside(v || null)}
                options={[
                  { value: 0, label: "The document (no version)" },
                  ...family.versions.map((v) => ({ value: v.id, label: `Version ${v.version_number} · ${v.role_label}` })),
                ]}
              />
              <span className="muted" style={{ fontSize: 12 }}>A draft is never filed. Make it a version when it is.</span>
            </div>
          </>
        ) : (
          <div className="reg-field">
            <span className="reg-field-label">What is it?</span>
            <Select aria-label="Kind of file" value={kind} onChange={setKind} options={FILE_KINDS} />
          </div>
        )}
        <Upload.Dragger maxCount={1} fileList={files} beforeUpload={() => false}
          onChange={({ fileList }) => setFiles(fileList.slice(-1))}>
          <p style={{ margin: 4 }}>
            <UploadOutlined /> Drop a PDF or Word file, or click to choose
          </p>
        </Upload.Dragger>
      </div>
    </Modal>
  );
}
