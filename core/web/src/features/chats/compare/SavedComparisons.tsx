import { Alert, Button, Input, Modal } from "antd";
import { useState } from "react";
import { ListRow } from "@caseorg/ui/shell/parts";
import { plural, utc } from "../format";
import { offsetText, type CompareQuery } from "./compareApi";
import { useSaveComparison, useSavedComparisons, type SavedHead } from "./savedApi";

function resultCounts(c: SavedHead) {
  const { identical, media_unavailable: unchecked = 0 } = c.summary.counts;
  const differences = plural(c.total - identical - unchecked, "difference");
  return unchecked ? `${differences} · ${unchecked} unchecked` : differences;
}

/** "Save this comparison": keep the rows on screen as a record, with a note. A saved comparison is never changed. */
export function SaveComparison({ code, query, onSaved }: { code: string; query: CompareQuery; onSaved: (c: SavedHead) => void }) {
  const save = useSaveComparison(code);
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const submit = () => save.mutate({ ...query, note }, { onSuccess: (c) => { setNote(""); setOpen(false); onSaved(c); } });
  return <>
    <Button type="primary" onClick={() => setOpen(true)}>Save this comparison</Button>
    <Modal open={open} title="Save this comparison" okText="Save" width={420} confirmLoading={save.isPending} onOk={submit} onCancel={() => setOpen(false)}>
      <p>The rows are kept as they are now, so you can review them.</p>
      <label>Note (optional)
        <Input autoFocus maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} onPressEnter={submit} />
      </label>
      {save.isError && <Alert type="error" showIcon title={save.error.message} />}
    </Modal>
  </>;
}

/** The comparisons saved earlier; one opens in place of the one on screen. */
export function SavedComparisons({ code, open, onOpen, onClose }: {
  code: string;
  /** Id of the saved comparison shown. */
  open?: number;
  onOpen: (c: SavedHead) => void;
  onClose: () => void;
}) {
  const saved = useSavedComparisons(code);
  const list = saved.data?.comparisons ?? [];
  return (
    <Modal open title="Saved comparisons" footer={null} onCancel={onClose}>
      {saved.isError && <Alert type="error" showIcon title={saved.error.message} />}
      {!list.length && !saved.isPending && !saved.isError && <p className="muted">None saved yet.</p>}
      <div role="list" aria-label="Saved comparisons">
        {list.map((c) => (
          <div role="listitem" key={c.id}>
            <ListRow selected={c.id === open} onClick={() => onOpen(c)} title={`${c.a.label} and ${c.b.label} · ${utc(c.created_at)}`}
              secondary={<span className="cmp-saved">
                Offset {offsetText(c.settings.offset_seconds)}, within {c.settings.tolerance_seconds} s ·{" "}
                {resultCounts(c)} · {c.reviewed ?? 0} reviewed
                {c.created_by && ` · ${c.created_by}`}
                {c.note && <span className="cmp-saved-note">{c.note}</span>}
              </span>} />
          </div>
        ))}
      </div>
    </Modal>
  );
}
