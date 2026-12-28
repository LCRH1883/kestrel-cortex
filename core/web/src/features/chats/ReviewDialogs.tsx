import { Alert, Checkbox, Input, Modal, Spin } from "antd";
import { useState } from "react";
import { plural } from "./format";
import type { tickable } from "./confidentialPick";
import { labels, type Mark, type Outgoing } from "./reviewDraft";

/** Name the section made by Ignore or Mark confidential. */
export function NameSection({ action, count, busy, onSave, onClose }: {
  action: Mark; count: number; busy: boolean; onSave: (name: string) => void; onClose: () => void;
}) {
  const [name, setName] = useState("");
  return <Modal open title={`${labels[action]}: name this section`} okText={action === "ignore" ? "Ignore" : "Mark confidential"}
    confirmLoading={busy} onCancel={onClose} onOk={() => onSave(name.trim())}>
    <p>{plural(count, "message")}. {action === "confidential"
      ? "Confidential is privileged: kept out of search, AI and evidence unless you choose it."
      : "Ignored messages are folded away and kept out of search, AI and evidence."}</p>
    <label>Name (optional)
      <Input autoFocus maxLength={200} value={name} placeholder="Named by its status and dates when left empty"
        onChange={e => setName(e.target.value)} onPressEnter={() => onSave(name.trim())} />
    </label>
    <p className="muted chat-small">It is listed under Marked sections, where you can rename or restore it.</p>
  </Modal>;
}

/** The exact text about to become evidence, its name, and the Confidential sections that can be ticked in. */
export function FilingPreview({ pending, title, setTitle, summary, ticks, onTick, overlap, searching, preview, saving, saveError, onSave, onClose }: {
  pending: Outgoing;
  title: string;
  setTitle: (title: string) => void;
  summary: string;
  ticks: ReturnType<typeof tickable>;
  onTick: (id: number, on: boolean) => void;
  /** How many of the chosen messages are in evidence already. */
  overlap: number;
  searching: boolean;
  preview: { data?: { text: string }; isPending: boolean; error: Error | null };
  saving: boolean;
  saveError: Error | null;
  onSave: () => void;
  onClose: () => void;
}) {
  return <Modal open width={760} title={pending.full ? "Preview full eligible log" : "Preview selected messages"}
    okText="Add to evidence" okButtonProps={{ disabled: !title.trim() || !preview.data || !!saveError }}
    confirmLoading={saving} cancelButtonProps={{ disabled: saving }}
    onCancel={() => { if (!saving) onClose(); }} onOk={onSave}>
    <label>Evidence name
      <Input maxLength={300} value={title} disabled={saving} onChange={e => setTitle(e.target.value)} />
    </label>
    <p>Evidence details will link back to this section of your private chat.</p>
    <strong>{summary}</strong>
    {ticks.length > 0 && <fieldset className="review-confidential" disabled={saving}>
      <legend>Confidential sections in this stretch</legend>
      <p className="muted chat-small">Confidential is privileged and stays out unless you tick it. Each tick you file
        with is written to the section's log.</p>
      {ticks.map(t => <Checkbox key={t.id} checked={pending.include.includes(t.id)} disabled={preview.isPending}
        onChange={e => onTick(t.id, e.target.checked)}>
        Include <strong>{t.label}</strong> · {plural(t.seqs.length, "message")}
      </Checkbox>)}
    </fieldset>}
    {overlap > 0 && <Alert showIcon type="warning"
      title={`${plural(overlap, "message")} already in evidence. Filing again creates a separate transcript.`} />}
    {pending.full && searching && <Alert showIcon type="warning"
      title="The full log includes eligible messages outside your search." />}
    {preview.isPending && <Spin />}
    {preview.error && <Alert type="error" title={preview.error.message} />}
    {saveError && <Alert type="error" title={saveError.message} />}
    {preview.data && <pre className="review-preview" tabIndex={0}>{preview.data.text}</pre>}
    <p>Only this text will be filed. Attachments and the original stay out. Later changes cannot remove filed text.</p>
  </Modal>;
}
