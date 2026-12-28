import "./templates.css";
import { useQueryClient } from "@tanstack/react-query";
import "./templates.css";
import { App as AntApp, Checkbox, Input, Modal } from "antd";
import { useEffect, useState } from "react";
import { ApiError, type ClaimRow } from "@caseorg/api-client/api";
import { saveAsTemplate, templatesKey } from "./templatesApi";

/** Save a claim's elements as a template of one's own. */
export function SaveAsTemplateModal({ code, claim, onClose }: { code: string; claim: ClaimRow | null; onClose: () => void }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [name, setName] = useState("");
  const [everyCase, setEveryCase] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setName(claim?.title ?? "");
    setEveryCase(false);
    setError(null);
  }, [claim]);

  async function save() {
    if (!claim) return;
    setBusy(true);
    try {
      const t = await saveAsTemplate(code, claim.local_id, name.trim(), everyCase);
      await qc.invalidateQueries({ queryKey: templatesKey });
      message.success(`Saved as the template ${t.name}.`);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't save the template.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={!!claim}
      title="Save as template"
      okText="Save"
      okButtonProps={{ disabled: !name.trim(), loading: busy }}
      onOk={save}
      onCancel={onClose}
      destroyOnHidden
    >
      <p className="ct-hint">
        Saves the elements of {claim?.local_id} as a checklist you can add to any case. Evidence and events are not
        copied.
      </p>
      <label className="ct-label" htmlFor="ct-name">Template name</label>
      <Input id="ct-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
      <div className="ct-gap">
        <Checkbox checked={everyCase} onChange={(e) => setEveryCase(e.target.checked)}>
          Also add to every new case
        </Checkbox>
      </div>
      {error && <p className="ct-error" role="alert">{error}</p>}
    </Modal>
  );
}
