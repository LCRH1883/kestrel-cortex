/** One record changed in two places: pick each detail from either copy, then save the mix as one record. */
import { Button, Radio } from "antd";
import { useState } from "react";
import type { MergePicks, SyncConflict } from "./sync";
import { mergeLeft, type ConflictAction } from "./syncConflictCopy";

export function ConflictMerge({ c, action, busy, onSave }: {
  c: SyncConflict;
  action: ConflictAction;
  busy: boolean;
  onSave: (picks: MergePicks) => void;
}) {
  const [picks, setPicks] = useState<MergePicks>({});
  const details = c.merge_details ?? [];
  const left = mergeLeft(details, picks);
  const sides = [["server", "Office server"], ["desktop", c.device || "Desktop"]] as const;
  return (
    <div className="set-merge">
      {details.map((detail) => (
        <Radio.Group
          key={detail.key}
          className="set-merge-row"
          aria-label={detail.label}
          disabled={busy}
          value={picks[detail.key]}
          onChange={(e) => setPicks((now) => ({ ...now, [detail.key]: e.target.value }))}
        >
          <span className="set-merge-name">{detail.label}</span>
          {sides.map(([side, name]) => (
            <Radio key={side} value={side}>
              <span className="settings-proc-meta">{name}</span>
              <span className="set-merge-value">{detail[side] || "(empty)"}</span>
            </Radio>
          ))}
        </Radio.Group>
      ))}
      <div className="set-inline">
        <Button type="primary" disabled={busy || left !== ""} onClick={() => onSave(picks)}>{action.label}</Button>
        <span className="settings-proc-meta" role="status">{left || action.effect}</span>
      </div>
    </div>
  );
}
