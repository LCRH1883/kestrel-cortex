import { Alert, Button, Input } from "antd";
import { useId, useState } from "react";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { plural, utc } from "../format";
import { offsetText, type CompareQuery } from "./compareApi";
import { useSaveComparison, useSavedComparisons, type SavedHead } from "./savedApi";

function resultCounts(c: SavedHead) {
  const { identical, media_unavailable: unchecked = 0 } = c.summary.counts;
  const differences = plural(c.total - identical - unchecked, "difference");
  return unchecked ? `${differences} · ${unchecked} unchecked` : differences;
}

/**
 * Left panel: keep the comparison on screen as a record, and open one saved earlier. A saved comparison is never
 * changed; comparing again with other settings and saving makes another one.
 */
export function SavedComparisons({ code, query, open, onOpen }: {
  code: string;
  /** The comparison on screen, when it is not a saved one. */
  query: CompareQuery | null;
  /** Id of the saved comparison shown. */
  open?: number;
  onOpen: (c: SavedHead | null) => void;
}) {
  const fid = useId();
  const saved = useSavedComparisons(code);
  const save = useSaveComparison(code);
  const [note, setNote] = useState("");
  const list = saved.data?.comparisons ?? [];
  return (
    <PanelSection title="Saved comparisons" count={list.length}>
      {open == null && query && (
        <div className="chat-form cmp-form">
          <label htmlFor={`${fid}-note`}>Note (optional)</label>
          <Input
            id={`${fid}-note`}
            size="small"
            maxLength={500}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <div className="cmp-buttons">
            <Button
              size="small"
              type="primary"
              loading={save.isPending}
              onClick={() => save.mutate({ ...query, note }, { onSuccess: (c) => (setNote(""), onOpen(c)) })}
            >
              Save this comparison
            </Button>
          </div>
          <p className="muted chat-small">Saving keeps the rows as they are now, so you can review them.</p>
        </div>
      )}
      {open != null && (
        <Button size="small" type="link" onClick={() => onOpen(null)}>
          Back to comparing now
        </Button>
      )}
      {save.isError && <Alert type="error" showIcon title={save.error.message} />}
      {saved.isError && <Alert type="error" showIcon title={saved.error.message} />}
      {list.length === 0 ? (
        !saved.isPending && <p className="muted chat-small">None saved yet.</p>
      ) : (
        <ul className="cmp-saved">
          {list.map((c) => (
            <li key={c.id} aria-current={c.id === open ? "true" : undefined}>
              <Button size="small" type={c.id === open ? "primary" : "text"} onClick={() => onOpen(c)}>
                {c.id === open ? "● " : ""}
                {c.a.label} and {c.b.label} · {utc(c.created_at)}
              </Button>
              <div className="muted chat-small">
                Offset {offsetText(c.settings.offset_seconds)}, within {c.settings.tolerance_seconds} s ·{" "}
                {resultCounts(c)} · {c.reviewed ?? 0} reviewed
                {c.created_by && ` · ${c.created_by}`}
              </div>
              {c.note && <div className="chat-small">{c.note}</div>}
            </li>
          ))}
        </ul>
      )}
    </PanelSection>
  );
}
