import { DownOutlined, TagOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, AutoComplete, Button, Dropdown, Modal, Segmented, Select } from "antd";
import { useEffect, useRef, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { RELEVANCE, SORTS, type Coding } from "./evidenceList";
import { count, outcomeText, undoSteps, type Change, type Outcome, type Step } from "./bulkCoding";

/** Tags and relevance for the case's evidence list. Kept under the list's query key so any review change refreshes it. */
export type CaseCoding = { tags: { name: string; color: string }[]; items: Coding };
export const codingKey = (code: string) => ["evidence", code, { part: "coding" }] as const;
const url = (code: string) => `proceedings/${encodeURIComponent(code)}/evidence-coding`;

export function useEvidenceCoding(code: string) {
  return useQuery({
    queryKey: codingKey(code),
    queryFn: ({ signal }) => api<CaseCoding>(url(code), { signal }),
    refetchOnWindowFocus: true,
  });
}

export { relevanceLabel } from "./bulkCoding";
import { relevanceLabel } from "./bulkCoding";

/** Tags and a reviewed relevance under a row's title, in words (never colour alone). */
export function CodingBadges({ coded }: { coded?: { tags: string[]; relevance: string } }) {
  if (!coded) return null;
  const reviewed = coded.relevance !== "unreviewed";
  if (!reviewed && !coded.tags.length) return null;
  return (
    <span className="ev-coding">
      {reviewed && <span className={`ev-relevance is-${coded.relevance}`}>{relevanceLabel(coded.relevance)}</span>}
      {coded.tags.map((name) => <span key={name} className="ev-tag"><TagOutlined aria-hidden /> {name}</span>)}
    </span>
  );
}

export function SortControl({ value, onChange, narrow }: { value: string; onChange: (value: string) => void; narrow?: boolean }) {
  return (
    <Select size="small" className="ev-sort" aria-label="Sort evidence by" value={value || "label"}
      popupMatchSelectWidth={false} labelRender={({ label }) => (narrow ? label : <>Sort: {label}</>)}
      options={SORTS.map((s) => ({ value: s.value, label: s.label }))}
      onChange={(next) => onChange(next === "label" ? "" : next)} />
  );
}

/** Tag or set relevance for every ticked row in one step (same records as the Review tab, one history entry each).
 * The outcome stays beside the buttons with an Undo until the selection changes. */
export function BulkCoding({ code, labels, present, disabled }: {
  code: string; labels: string[];
  /** Tags already on the ticked rows (offered for removal). */
  present: string[];
  disabled?: boolean;
}) {
  const qc = useQueryClient();
  const allTags = useQuery({ queryKey: ["tags"], queryFn: () => api<{ name: string }[]>("tags") });
  const { message } = App.useApp();
  const [tagging, setTagging] = useState(false);
  const [mode, setMode] = useState<"add" | "remove">("add");
  const [name, setName] = useState("");
  const [last, setLast] = useState<{ text: string; undo: Step[] }>();
  const selection = labels.join("\n");
  const shown = useRef(selection);
  useEffect(() => {
    shown.current = selection;
    setLast(undefined);
  }, [selection]);
  const apply = useMutation({
    mutationFn: async ({ steps }: { steps: Step[]; undoing?: boolean; selection: string }) => {
      const results: Outcome[] = [];
      for (const step of steps) {
        results.push(await api<Outcome>(url(code), { method: "POST", body: JSON.stringify({ labels: step.labels, ...step.change }) }));
      }
      return results;
    },
    onSuccess: ([result], { steps, undoing, selection: asked }) => {
      // Ticking other rows while this ran: say what happened, but never offer an Undo beside a different selection.
      const stale = asked !== shown.current;
      if (undoing) {
        const history = steps.some((step) => step.change.relevance);
        const text = history ? "Undone. Each item's earlier call is added back to its review history." : "Undone.";
        if (stale) message.success(text);
        else setLast({ text, undo: [] });
        return;
      }
      const change = steps[0].change;
      const { level, text } = outcomeText(result, change);
      if (stale) message[level](text || "Nothing to change.");
      else {
        if (level === "warning") message.warning(text);
        setLast({ text: text || "Nothing to change.", undo: undoSteps(result, change) });
      }
      setTagging(false);
      setName("");
    },
    onError: (e: Error) => message.error(e.message),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["evidence", code] });
      void qc.invalidateQueries({ queryKey: ["item-review"] });
      void qc.invalidateQueries({ queryKey: ["tags"] });
    },
  });
  const run = (change: Change) => apply.mutate({ steps: [{ labels, change }], selection });
  const busy = disabled || apply.isPending;
  const trimmed = name.trim();
  const tags = mode === "remove" ? present : (allTags.data ?? []).map((t) => t.name);
  return (
    <>
      <Button size="small" icon={<TagOutlined aria-hidden />} disabled={busy} onClick={() => setTagging(true)}>Tag…</Button>
      <Dropdown disabled={busy} trigger={["click"]} menu={{
        items: RELEVANCE.map((r) => ({ key: r.value, label: r.label })),
        onClick: ({ key }) => run({ relevance: key }),
      }}>
        <Button size="small" loading={apply.isPending && !tagging}>Set relevance <DownOutlined aria-hidden /></Button>
      </Dropdown>
      <span className="ev-bulk-last" role="status">
        {last?.text}
        {!!last?.undo.length && (
          <Button size="small" type="link" disabled={busy} onClick={() => apply.mutate({ steps: last.undo, undoing: true, selection })}>
            Undo
          </Button>
        )}
      </span>
      <Modal open={tagging} title={`Tag ${count(labels.length)}`} destroyOnHidden
        okText={mode === "add" ? `Add tag to ${count(labels.length)}` : `Remove tag from ${count(labels.length)}`}
        okButtonProps={{ disabled: !trimmed || trimmed.length > 60 || apply.isPending }}
        cancelButtonProps={{ disabled: apply.isPending }}
        onCancel={() => { if (!apply.isPending) setTagging(false); }}
        onOk={() => run(mode === "add" ? { add_tag: trimmed } : { remove_tag: trimmed })}>
        <div className="form-rows">
          <Segmented block value={mode} onChange={(v) => setMode(v as "add" | "remove")}
            options={[{ value: "add", label: "Add a tag" }, { value: "remove", label: "Remove a tag" }]} />
          <label className="field-label" htmlFor="ev-bulk-tag">Tag</label>
          <AutoComplete id="ev-bulk-tag" value={name} onChange={setName} autoFocus maxLength={60}
            placeholder={mode === "add" ? "Choose or type a new tag" : "Choose a tag"}
            options={tags.filter((t) => t.toLowerCase().includes(trimmed.toLowerCase())).map((t) => ({ value: t }))}
          />
          {trimmed.length > 60 && <span role="alert" className="note">Use at most 60 characters.</span>}
          <p className="note" style={{ margin: 0 }}>
            Tags are private working labels. They apply wherever the file is used and never change the file.
          </p>
        </div>
      </Modal>
    </>
  );
}
