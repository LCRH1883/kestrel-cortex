import { useMutation } from "@tanstack/react-query";
import { App as AntApp, Button, Input, Space } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { keyOrder, keyPlace, keyStatus, type AiKeyState } from "./keyWords";

/** Save, replace or remove one API key. `path` is the provider's or agent's key address. */
export function AiKeyField({
  name,
  path,
  state,
  onChanged,
  onClose,
}: {
  name: string;
  path: string;
  state: AiKeyState;
  onChanged: () => void;
  onClose: () => void;
}) {
  const { message, modal } = AntApp.useApp();
  const [draft, setDraft] = useState("");

  const change = useMutation({
    mutationFn: (key: string | null) =>
      api(path, key === null ? { method: "DELETE" } : { method: "PUT", body: JSON.stringify({ key }) }),
    onSuccess: (_res, key) => {
      setDraft("");
      onChanged();
      message.success(key === null ? `Key removed from ${keyPlace(state)}.` : `Key saved in ${keyPlace(state)}.`);
    },
    onError: (err: Error) => message.error(err.message || "Could not change the key."),
    // The request holds the key: do not keep it in memory after the answer.
    gcTime: 0,
  });

  function confirmRemove() {
    modal.confirm({
      title: `Remove the saved key for ${name}?`,
      content: `It is deleted from ${keyPlace(state)}. To use it again you will need to paste it again.`,
      okText: "Remove",
      okType: "danger",
      onOk: () => change.mutateAsync(null).catch(() => undefined),
    });
  }

  return (
    <section aria-label={`API key for ${name}`} className="set-key">
      <div role="status">{keyStatus(state)}</div>
      {state.can_save && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (draft.trim()) change.mutate(draft.trim());
          }}
        >
          <Space.Compact block>
            <Input.Password
              aria-label={`API key for ${name}`}
              placeholder={state.saved ? "Paste a new key to replace the saved one" : "Paste the key"}
              autoComplete="off"
              visibilityToggle={false}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
            />
            <Button type="primary" htmlType="submit" disabled={!draft.trim()} loading={change.isPending}>
              {state.saved ? "Replace" : "Save"}
            </Button>
          </Space.Compact>
        </form>
      )}
      <div className="settings-note">{keyOrder(state)}</div>
      <Space size={6}>
        {state.saved && (
          <Button danger disabled={change.isPending} onClick={confirmRemove}>
            Remove key
          </Button>
        )}
        <Button onClick={onClose}>
          Close
        </Button>
      </Space>
    </section>
  );
}
