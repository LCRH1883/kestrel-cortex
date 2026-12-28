import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Input, Modal, Radio } from "antd";
import { useId, useState } from "react";
import { thingsApi, type Option } from "./api";
import { KindIcon } from "./KindIcon";
import { parseAliases, type ThingKind } from "./thingWords";

/** Add a place or thing to this case: kind, name and, optionally, other names. */
export function AddThingModal({ open, code, kinds, defaultName = "", onClose, onCreated }: {
  open: boolean;
  code: string;
  kinds: Option<ThingKind>[];
  defaultName?: string;
  onClose: () => void;
  onCreated?: (id: number) => void;
}) {
  const fid = useId();
  const client = useQueryClient();
  const [kind, setKind] = useState<ThingKind>("place");
  const [name, setName] = useState(defaultName);
  const [aliases, setAliases] = useState("");
  const create = useMutation({
    mutationFn: () => thingsApi.create(code, { kind, name: name.trim(), aliases: parseAliases(aliases) }),
    onSuccess: (thing) => {
      client.invalidateQueries({ queryKey: ["things", code] });
      setName("");
      setAliases("");
      onCreated?.(thing.id);
      onClose();
    },
  });
  return (
    <Modal
      open={open}
      title="Add place or thing"
      okText="Add"
      onOk={() => create.mutate()}
      okButtonProps={{ disabled: !name.trim(), loading: create.isPending }}
      onCancel={onClose}
      destroyOnHidden
    >
      <div className="th-form">
        <span id={`${fid}-kind`}>Kind</span>
        <Radio.Group aria-labelledby={`${fid}-kind`} value={kind} onChange={(e) => setKind(e.target.value)}>
          {kinds.map((k) => (
            <Radio key={k.value} value={k.value}>
              <KindIcon kind={k.value} /> {k.label}
            </Radio>
          ))}
        </Radio.Group>
        <label htmlFor={`${fid}-name`}>Name</label>
        <Input id={`${fid}-name`} value={name} maxLength={300} autoFocus onChange={(e) => setName(e.target.value)}
          onPressEnter={() => name.trim() && create.mutate()} />
        <label htmlFor={`${fid}-aka`}>Also known as</label>
        <Input id={`${fid}-aka`} value={aliases} placeholder="Separate names with commas"
          onChange={(e) => setAliases(e.target.value)} />
        {create.isError && <Alert type="error" showIcon title={(create.error as Error).message} />}
      </div>
    </Modal>
  );
}
