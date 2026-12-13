import { Modal, Select } from "antd";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { moveVersion } from "./api";
import type { RegisterFamilyDetail, RegisterListResponse, RegisterVersion } from "./types";

/** Move a version filed under the wrong document (or a whole one-version document) under another document. */
export function MoveVersionModal({ code, family, version, onClose, onMoved }: {
  code: string;
  family: RegisterFamilyDetail;
  version: RegisterVersion | null;
  onClose: () => void;
  onMoved: (target: RegisterFamilyDetail) => void;
}) {
  const [to, setTo] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const docs = useQuery({
    queryKey: ["register-move-targets", code],
    queryFn: () => api<RegisterListResponse>(`proceedings/${encodeURIComponent(code)}/documents?auto_sync=0`),
    enabled: !!version,
  });
  const options = (docs.data?.items ?? [])
    .filter((r) => r.id !== family.id)
    .map((r) => ({
      value: r.id,
      label: [r.display_label, r.current_version?.evidence?.label, r.meaningful_date ?? "Undated"]
        .filter(Boolean)
        .join(" · "),
    }));

  async function save() {
    if (!version || !to) return;
    setBusy(true);
    setError(null);
    try {
      onMoved(await moveVersion(code, family.id, version.id, to));
      setTo(null);
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={!!version} onCancel={onClose} onOk={save} okText="Move" okButtonProps={{ disabled: !to }}
      confirmLoading={busy} title={version ? (family.versions.length === 1 ? `Make “${family.display_label}” a version of another document`
        : `Move version ${version.version_number} to another document`) : ""} destroyOnHidden>
      <div className="reg-form-grid">
        {error && <div role="alert" style={{ color: "var(--danger, #B42318)" }}>{error}</div>}
        <span>It becomes that document’s newest, current version and names it; its service records go with it. Moving a document’s only version merges the document into the other one.</span>
        <Select showSearch aria-label="Document to move it to" placeholder="Choose a document…" value={to ?? undefined}
          onChange={setTo} options={options} loading={docs.isLoading}
          filterOption={(input, opt) => String(opt?.label ?? "").toLowerCase().includes(input.toLowerCase())} />
      </div>
    </Modal>
  );
}
