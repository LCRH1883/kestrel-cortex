import { OrderedListOutlined } from "@caseorg/ui/icons";
import { Button, Checkbox, Popover, Select } from "antd";
import { useState } from "react";
import type { MainNumbering, PartNumberingStyle, SubNumbering } from "../types";

const MAIN: { value: MainNumbering; label: string }[] = [
  { value: "1", label: "1, 2, 3" },
  { value: "A", label: "A, B, C" },
  { value: "a", label: "a, b, c" },
  { value: "I", label: "I, II, III" },
  { value: "i", label: "i, ii, iii" },
];
const SUB: { value: SubNumbering; label: string }[] = [
  { value: "(a)", label: "(a), (b), (c)" },
  { value: "(i)", label: "(i), (ii), (iii)" },
  { value: "(1)", label: "(1), (2), (3)" },
  { value: "(A)", label: "(A), (B), (C)" },
  { value: "(I)", label: "(I), (II), (III)" },
];
export const DEFAULT_STYLE: PartNumberingStyle = { main: "1", sub: "(a)", subsub: "(i)", restart: true };

interface Props {
  part: string;
  count: number;
  /** How many of them the amendment added or changed. */
  amended?: number;
  style: PartNumberingStyle;
  allTicked: boolean;
  onTickAll: () => void;
  onStyle: (style: PartNumberingStyle) => void;
}

/** A Part's heading in the paragraph list: name, count, tick all, and its numbering style. */
export function PartHeader({ part, count, amended = 0, style, allTicked, onTickAll, onStyle }: Props) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(style);
  const sample = MAIN.find((m) => m.value === style.main)?.label.split(",")[0] ?? "1";

  const form = (
    <div style={{ display: "grid", gap: 8, width: 260 }}>
      <label className="reg-field">
        <span className="reg-field-label">Main paragraphs</span>
        <Select size="small" value={draft.main} options={MAIN} onChange={(main) => setDraft({ ...draft, main })} />
      </label>
      <label className="reg-field">
        <span className="reg-field-label">Sub-paragraphs</span>
        <Select size="small" value={draft.sub} options={SUB} onChange={(sub) => setDraft({ ...draft, sub })} />
      </label>
      <label className="reg-field">
        <span className="reg-field-label">Sub-sub-paragraphs</span>
        <Select size="small" value={draft.subsub} options={SUB} onChange={(subsub) => setDraft({ ...draft, subsub })} />
      </label>
      <Checkbox checked={!draft.restart} onChange={(e) => setDraft({ ...draft, restart: !e.target.checked })}>
        Continue numbering from the Part before
      </Checkbox>
      <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
        <Button size="small" onClick={() => setOpen(false)}>
          Cancel
        </Button>
        <Button
          size="small"
          type="primary"
          onClick={() => {
            setOpen(false);
            onStyle(draft);
          }}
        >
          Renumber this Part
        </Button>
      </div>
    </div>
  );

  return (
    <div className="reg-part-head">
      <strong>{part || "No part"}</strong>
      <span className="muted num">{count}{amended > 0 && ` · ${amended} amended`}</span>
      <Button size="small" type="link" disabled={!count} onClick={onTickAll}>
        {allTicked ? "Untick all" : "Tick all"}
      </Button>
      <Popover
        trigger="click"
        open={open}
        onOpenChange={(o) => {
          setOpen(o);
          if (o) setDraft(style);
        }}
        content={form}
        title={`Numbering · ${part || "No part"}`}
      >
        <Button size="small" type="text" icon={<OrderedListOutlined />} aria-label={`Numbering style for ${part || "No part"}`}>
          {sample} · {style.sub}
          {!style.restart ? " · continues" : ""}
        </Button>
      </Popover>
    </div>
  );
}
