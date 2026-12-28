import "./templates.css";
import { PlusOutlined } from "@caseorg/ui/icons";
import "./templates.css";
import { useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Modal } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import {
  allegationReady,
  createAllegation,
  emptyAllegation,
  NewAllegationFields,
  partyForAllegation,
  type NewAllegationValue,
} from "@caseorg/viewers/pdf/NewAllegation";
import { applyTemplate } from "./templatesApi";
import { TemplatePicker } from "./TemplatePicker";

type Mode = "blank" | "template";

/**
 * Add an allegation directly on the Claims page (the next A-number), without starting from a passage: blank, or
 * from a claim template whose elements arrive marked to review. Its party may be left for later.
 */
export function NewAllegationButton({ code, primary }: { code: string; primary?: boolean }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { message, modal } = AntApp.useApp();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<Mode>("blank");
  const [templateId, setTemplateId] = useState<number | undefined>();
  const [value, setValue] = useState<NewAllegationValue>({ ...emptyAllegation(), later: true });

  async function added(localId: string) {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["claims", code] }),
      qc.invalidateQueries({ queryKey: ["matrix", code] }),
      qc.invalidateQueries({ queryKey: ["proceedings"] }),
      qc.invalidateQueries({ queryKey: ["proceeding", code] }),
    ]);
    message.success(`${localId} added.`);
    setOpen(false);
    setValue({ ...emptyAllegation(), later: true });
    setTemplateId(undefined);
    navigate(`/c/${code}/claims/${localId}`);
  }

  async function fromTemplate(id: number) {
    try {
      const claim = await applyTemplate(code, id);
      await added(claim.local_id);
    } catch (err) {
      if (err instanceof ApiError && err.data?.code === "already_applied") {
        // Applying the same template twice asks first.
        modal.confirm({
          title: "Add this template again?",
          content: err.message,
          okText: "Add again",
          onOk: async () => {
            try {
              await added((await applyTemplate(code, id, true)).local_id);
            } catch (again) {
              message.error(again instanceof ApiError ? again.message : "Couldn't add the allegation.");
            }
          },
        });
        return;
      }
      throw err;
    }
  }

  async function save() {
    setBusy(true);
    try {
      if (mode === "template") {
        if (templateId != null) await fromTemplate(templateId);
      } else {
        const claim = await createAllegation(code, value.title, await partyForAllegation(code, value));
        await added(claim.local_id);
      }
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : "Couldn't add the allegation.");
    } finally {
      setBusy(false);
    }
  }

  const ready = mode === "template" ? templateId != null : allegationReady(value);

  return (
    <>
      <Button size="small" type={primary ? "primary" : "text"} icon={<PlusOutlined />} onClick={() => setOpen(true)} aria-label="New claim">
        {primary ? "New claim" : undefined}
      </Button>
      <Modal
        open={open}
        title="Add claim"
        width={mode === "template" ? 880 : undefined}
        okText={mode === "template" ? "Add to case" : "Add"}
        okButtonProps={{ disabled: !ready, loading: busy }}
        onOk={save}
        onCancel={() => setOpen(false)}
        destroyOnHidden
      >
        <div className="ct-tabs">
          <ViewTabs
            label="Start from"
            active={mode}
            onSelect={(key) => setMode(key as Mode)}
            tabs={[
              { key: "blank", label: "Blank", count: null },
              { key: "template", label: "From a template", count: null },
            ]}
            trailing={mode === "template" && <span className="cl-meta">A template adds the claim and its checklist of things to prove.</span>}
          />
        </div>
        {mode === "template" ? (
          <TemplatePicker value={templateId} onChange={setTemplateId} />
        ) : (
          <>
            <NewAllegationFields code={code} value={value} onChange={setValue} allowLater />
            <p className="ct-hint">
              Link evidence to it afterwards: select a passage in the reader and choose Link to claim.
            </p>
          </>
        )}
      </Modal>
    </>
  );
}
