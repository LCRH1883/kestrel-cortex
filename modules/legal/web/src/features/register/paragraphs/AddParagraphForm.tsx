import { PlusOutlined } from "@caseorg/ui/icons";
import { AutoComplete, Button, Input, InputNumber, Select } from "antd";
import { useState } from "react";
import type { RegisterParagraphRow } from "../types";

interface Props {
  paragraphs: RegisterParagraphRow[];
  busy: boolean;
  onAdd: (body: Record<string, unknown>) => Promise<boolean>;
  onClose: () => void;
}

const LEVELS = [
  { value: 0, label: "Main paragraph" },
  { value: 1, label: "Sub-paragraph" },
  { value: 2, label: "Sub-sub-paragraph" },
];

/** Add a paragraph by hand, at a chosen place. Its label is automatic unless one is typed. */
export function AddParagraphForm({ paragraphs, busy, onAdd, onClose }: Props) {
  const parts = [...new Set(paragraphs.map((p) => p.part))];
  const last = paragraphs[paragraphs.length - 1];
  const [after, setAfter] = useState<number>(last?.id ?? 0);
  const [part, setPart] = useState<string>(last?.part ?? "");
  const [level, setLevel] = useState(0);
  const [label, setLabel] = useState("");
  const [page, setPage] = useState<number | null>(last?.page_end ?? last?.page ?? null);
  const [text, setText] = useState("");

  const placeOptions = [
    { value: 0, label: "At the start" },
    ...paragraphs.map((p) => ({
      value: p.id,
      label: p.kind === "heading" ? `After heading “${p.text.slice(0, 40)}”` : `After ¶ ${p.label}${p.part ? ` · ${p.part}` : ""}`,
    })),
  ];

  function pickAfter(id: number) {
    setAfter(id);
    const prev = paragraphs.find((p) => p.id === id);
    if (prev) {
      setPart(prev.part);
      if (prev.page) setPage(prev.page_end ?? prev.page);
    }
  }

  async function submit() {
    const ok = await onAdd({
      after_id: after,
      part,
      level,
      label: label.trim(),
      page,
      text,
    });
    if (ok) {
      setText("");
      setLabel("");
    }
  }

  return (
    <div className="reg-form-grid reg-add-para">
      <div className="reg-form-row2">
        <label className="reg-field">
          <span className="reg-field-label">Place</span>
          <Select size="small" showSearch optionFilterProp="label" value={after} onChange={pickAfter} options={placeOptions} />
        </label>
        <label className="reg-field">
          <span className="reg-field-label">Part</span>
          <AutoComplete
            size="small"
            value={part}
            onChange={setPart}
            options={parts.map((p) => ({ value: p, label: p || "No part" }))}
            placeholder="Part 1: Statement of facts"
          />
        </label>
      </div>
      <div className="reg-add-row">
        <Select size="small" value={level} onChange={setLevel} options={LEVELS} aria-label="Level" />
        <Input
          size="small"
          value={label}
          onChange={(e) => setLabel(e.target.value)}
          placeholder="Label: automatic"
          aria-label="Label (leave empty to number automatically)"
        />
        <InputNumber
          size="small"
          min={1}
          value={page}
          onChange={(v) => setPage(v == null ? null : Number(v))}
          placeholder="PDF page"
          aria-label="PDF page"
          className="reg-add-page"
        />
      </div>
      <Input.TextArea
        size="small"
        autoSize={{ minRows: 2, maxRows: 5 }}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="Paragraph text (exact printed wording)"
      />
      <div className="court-buttons">
        <Button size="small" type="primary" icon={<PlusOutlined />} loading={busy} disabled={!text.trim()} onClick={submit}>
          Add paragraph
        </Button>
        <Button size="small" onClick={onClose}>Cancel</Button>
      </div>
    </div>
  );
}
