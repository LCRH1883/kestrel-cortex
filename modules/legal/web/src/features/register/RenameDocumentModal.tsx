import { formatDate } from "@caseorg/ui/time/zoneTime";
import { CloseOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Checkbox, Input, Modal, Space, Tag } from "antd";
import { useEffect, useState } from "react";
import { renameDocument } from "./api";
import type { RegisterFamilyDetail } from "./types";

interface Props {
  code: string;
  family: RegisterFamilyDetail;
  open: boolean;
  onClose: () => void;
  onSaved: (updated: RegisterFamilyDetail) => void;
}

/** Title, short name and other names of a court document, with the title each version carried. */
export function RenameDocumentModal({ code, family, open, onClose, onSaved }: Props) {
  const [title, setTitle] = useState("");
  const [shortName, setShortName] = useState("");
  const [names, setNames] = useState<string[]>([]);
  const [adding, setAdding] = useState("");
  const [keepOld, setKeepOld] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setTitle(family.display_label);
    setShortName(family.short_name ?? "");
    setNames(family.other_names ?? []);
    setAdding("");
    setKeepOld(true);
    setError(null);
  }, [open, family]);

  function addName() {
    const n = adding.trim();
    if (n && !names.some((x) => x.toLowerCase() === n.toLowerCase())) setNames([...names, n]);
    setAdding("");
  }

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const pending = adding.trim() ? [...names, adding.trim()] : names;
      const updated = await renameDocument(code, family.id, {
        display_label: title.trim(),
        short_name: shortName.trim(),
        other_names: pending,
        keep_old_name: keepOld,
      });
      onSaved(updated);
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const changed = title.trim() !== family.display_label;
  const history = [...family.versions].sort((a, b) => b.version_number - a.version_number);

  return (
    <Modal open={open} onCancel={onClose} onOk={save} okText="Save" confirmLoading={busy} title="Rename document"
      okButtonProps={{ disabled: !title.trim() }} width={520} destroyOnHidden>
      <div className="reg-form-grid">
        {error && <Alert type="error" showIcon title={error} />}
        <div className="reg-field">
          <label className="reg-field-label" htmlFor="rename-title">Title</label>
          <Input id="rename-title" value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} />
          {changed && (
            <Checkbox checked={keepOld} onChange={(e) => setKeepOld(e.target.checked)}>
              Keep “{family.display_label}” as another name
            </Checkbox>
          )}
        </div>
        <div className="reg-field">
          <label className="reg-field-label" htmlFor="rename-short">Short name (optional)</label>
          <Input id="rename-short" value={shortName} maxLength={80} placeholder="Short document name"
            onChange={(e) => setShortName(e.target.value)} />
        </div>
        <div className="reg-field">
          <span className="reg-field-label">Other names it’s known by</span>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {names.map((n) => (
              <Tag key={n} closable closeIcon={<CloseOutlined aria-label={`Remove ${n}`} />}
                onClose={() => setNames(names.filter((x) => x !== n))}>
                {n}
              </Tag>
            ))}
          </div>
          <Space.Compact style={{ width: "100%" }}>
            <Input aria-label="Add another name" value={adding} placeholder="Add a name…" maxLength={300}
              onChange={(e) => setAdding(e.target.value)} onPressEnter={addName} />
            <Button icon={<PlusOutlined />} onClick={addName} disabled={!adding.trim()}>Add</Button>
          </Space.Compact>
          <span className="muted" style={{ fontSize: 12 }}>Search finds the document by any of these.</span>
        </div>
        <div className="reg-field">
          <span className="reg-field-label">Title history</span>
          {history.map((v) => (
            <div key={v.id}>
              v{v.version_number} · {v.title || <span className="muted">title not recorded</span>}
              {v.meaningful_date && <span className="muted num"> · {formatDate(v.meaningful_date)}</span>}
            </div>
          ))}
          <span className="muted" style={{ fontSize: 12 }}>
            Each version keeps the title printed on it. Renaming changes the document’s name, not old versions.
          </span>
        </div>
      </div>
    </Modal>
  );
}
