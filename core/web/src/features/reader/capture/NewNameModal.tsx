import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Input, Modal, Select } from "antd";
import { useState } from "react";
import { captureApi, type NewNameKind } from "./api";

const KINDS: { value: NewNameKind; label: string; word: string }[] = [
  { value: "person", label: "Person", word: "person" },
  { value: "organization", label: "Organisation", word: "organisation" },
  { value: "place", label: "Place", word: "place" },
  { value: "object", label: "Object", word: "object" },
  { value: "document_not_held", label: "Document not held", word: "document" },
  { value: "other", label: "Other thing", word: "thing" },
];

/** First 200 characters of the selected words on one line: the starting name the person checks. */
export const nameFromSelection = (text: string) => text.replace(/\s+/g, " ").trim().slice(0, 200);

/**
 * "New person or thing" from the reader's selection menu: the selected words become the name, and nothing is added
 * until the person checks the name and kind and confirms.
 */
export function NewNameModal({ code, text, onClose }: { code: string; text: string | null; onClose: () => void }) {
  return text === null ? null : <NewNameForm key={text} code={code} text={text} onClose={onClose} />;
}

function NewNameForm({ code, text, onClose }: { code: string; text: string; onClose: () => void }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [name, setName] = useState(nameFromSelection(text));
  const [kind, setKind] = useState<NewNameKind>("person");
  const add = useMutation({
    mutationFn: () => captureApi.newName(code, name.trim(), kind),
    onSuccess: (made) => {
      void qc.invalidateQueries({ queryKey: ["capture-people", code] });
      void qc.invalidateQueries({ queryKey: ["things", code] });
      message.success(`Added ${made.name} to this case. Type @ in an event's wording to link it.`);
      onClose();
    },
    onError: (e: Error) => message.error(e.message),
  });
  const word = KINDS.find((k) => k.value === kind)?.word ?? "it";
  return (
    <Modal open title="New person or thing" okText={`Add ${word}`} onCancel={onClose}
      onOk={() => add.mutate()} okButtonProps={{ disabled: !name.trim(), loading: add.isPending }}>
      <p className="muted">Check the name and what it is. It is added to this case only when you confirm.</p>
      <div className="capture-field">
        <label htmlFor="new-name">Name</label>
        <Input id="new-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="capture-field">
        <label htmlFor="new-name-kind">What it is</label>
        <Select id="new-name-kind" value={kind} onChange={setKind} options={KINDS} style={{ width: "100%" }} />
      </div>
    </Modal>
  );
}
