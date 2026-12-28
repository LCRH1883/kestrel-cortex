import { useState } from "react";
import { Alert, Button, Input, Modal, Select } from "antd";
import { useQueryClient } from "@tanstack/react-query";
import type { usePalette } from "./PeopleColours";
import { plural } from "./format";

export function LinkSender({ palette, senderKey, count, onSave, onClose, newName }: {
  palette: ReturnType<typeof usePalette>;
  senderKey: string;
  /** Messages from this sender in the whole export, when known. */
  count?: number;
  onSave: (party: number | null, newName?: string) => Promise<unknown>;
  onClose: () => void;
  /** Open on "Add a new person", with this name filled in. */
  newName?: string;
}) {
  const sender = palette.senders.find(s => s.key === senderKey);
  const client = useQueryClient();
  const [create, setCreate] = useState(newName != null);
  const [name, setName] = useState(newName || sender?.name || "");
  const [person, setPerson] = useState(sender?.party ?? undefined);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const options = palette.query.data?.map(p => ({ value: p.id, label: `${p.name} · ${p.role}` }));
  const duplicate = palette.query.data?.some(p => p.name.toLowerCase() === name.trim().toLowerCase());
  async function save() {
    setSaving(true);
    try {
      await onSave(create ? null : person!, create ? name.trim() : undefined);
      // The caller refreshes what is on screen. Mark the rest stale without waiting for it (a side-by-side view of
      // several large chats takes a while to reload), and fetch the case people again for a new one.
      void client.invalidateQueries({ refetchType: "none" });
      if (create) void palette.query.refetch();
      onClose();
    } catch (e) {
      setError((e as Error).message);
      setSaving(false);
    }
  }
  return <Modal open title="Link as a person" onCancel={() => !saving && onClose()}
    onOk={save} okText={create ? "Add to case and link" : "Link sender"} confirmLoading={saving}
    okButtonProps={{ disabled: !sender || (create ? !name.trim() : !person) }}>
    <p>Link <b>{sender?.name} {sender?.detail}</b> across
      all {count != null ? <b>{plural(count, "message")}</b> : "messages"} from this sender
      in the export, including messages outside this view. Original text stays unchanged.</p>
    {create ? <>
      <label htmlFor="sender-person-name">Name in this case</label>
      <Input id="sender-person-name" value={name} maxLength={200} onChange={e => setName(e.target.value)} />
      <p>The name will appear in the case as a proposed person mentioned in the chat. Message text stays out.</p>
      {duplicate && <Alert type="warning" title="Someone with this name is already in the case. Check existing people first." />}
    </> : <Select style={{ width: "100%" }} aria-label="Existing case person" placeholder="Choose a case person"
      showSearch={{ optionFilterProp: "label" }} value={person} onChange={setPerson}
      loading={palette.query.isPending} options={options} />}
    <Button type="link" disabled={saving} onClick={() => setCreate(!create)}>
      {create ? "Choose an existing person" : "Add a new person to the case"}
    </Button>
    {(error || palette.query.error) && <Alert type="error" title={error || palette.query.error?.message} />}
  </Modal>;
}
