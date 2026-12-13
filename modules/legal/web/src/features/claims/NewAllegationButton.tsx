import { PlusOutlined } from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Modal } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import {
  allegationReady,
  createAllegation,
  emptyAllegation,
  NewAllegationFields,
  partyForAllegation,
  type NewAllegationValue,
} from "@caseorg/viewers/pdf/NewAllegation";

/**
 * Add an allegation directly on the Claims page (the next A-number), without starting from a passage. Its
 * party may be left for later; evidence is linked from the reader as usual.
 */
export function NewAllegationButton({ code, primary }: { code: string; primary?: boolean }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { message } = AntApp.useApp();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [value, setValue] = useState<NewAllegationValue>({ ...emptyAllegation(), later: true });

  async function save() {
    setBusy(true);
    try {
      const claim = await createAllegation(code, value.title, await partyForAllegation(code, value));
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["claims", code] }),
        qc.invalidateQueries({ queryKey: ["matrix", code] }),
        qc.invalidateQueries({ queryKey: ["proceedings"] }),
        qc.invalidateQueries({ queryKey: ["proceeding", code] }),
      ]);
      message.success(`${claim.local_id} added.`);
      setOpen(false);
      setValue({ ...emptyAllegation(), later: true });
      navigate(`/c/${code}/claims/${claim.local_id}`);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : "Couldn't add the allegation.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Button size="small" type={primary ? "primary" : "text"} icon={<PlusOutlined />} onClick={() => setOpen(true)} aria-label="New allegation">
        {primary ? "New allegation" : undefined}
      </Button>
      <Modal
        open={open}
        title="New allegation"
        okText="Add"
        okButtonProps={{ disabled: !allegationReady(value), loading: busy }}
        onOk={save}
        onCancel={() => setOpen(false)}
        destroyOnHidden
      >
        <NewAllegationFields code={code} value={value} onChange={setValue} allowLater />
        <p className="note" style={{ marginTop: 8 }}>
          Link evidence to it afterwards: select a passage in the reader and choose Link to claim.
        </p>
      </Modal>
    </>
  );
}
