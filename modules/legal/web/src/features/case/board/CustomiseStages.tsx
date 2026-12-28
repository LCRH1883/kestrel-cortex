import { ArrowDownOutlined, ArrowUpOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Drawer, Input } from "antd";
import { useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { reorderStages, type CaseStage } from "./board";
import { addStage, orderStages, stagesKey, updateStage } from "./stagesApi";

/** Customise stages: rename, reorder, add and hide. Nothing is deleted; a hidden stage can be shown again. */
export function CustomiseStages({ open, stages, onClose }: { open: boolean; stages: CaseStage[]; onClose: () => void }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [renaming, setRenaming] = useState<{ id: number; name: string } | null>(null);
  const [adding, setAdding] = useState("");
  const [busy, setBusy] = useState(false);
  const sorted = [...stages].sort((a, b) => a.position - b.position || a.id - b.id);

  async function run(fn: () => Promise<unknown>) {
    setBusy(true);
    try {
      await fn();
      await Promise.all([qc.invalidateQueries({ queryKey: stagesKey }), qc.invalidateQueries({ queryKey: ["proceedings"] })]);
      return true;
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : "Couldn't change the stages.");
      return false;
    } finally {
      setBusy(false);
    }
  }

  return (
    <Drawer open={open} onClose={onClose} title="Customise stages" size={360}>
      <p className="muted">Cases in a hidden stage show under No stage until you move them.</p>
      <ol className="cs-list">
        {sorted.map((s, i) => (
          <li key={s.id} className="cs-item">
            {renaming?.id === s.id ? (
              <Input
                size="small"
                autoFocus
                aria-label={`New name for ${s.name}`}
                value={renaming.name}
                maxLength={60}
                onChange={(e) => setRenaming({ id: s.id, name: e.target.value })}
                onPressEnter={async () => (await run(() => updateStage(s.id, { name: renaming.name }))) && setRenaming(null)}
                onKeyDown={(e) => e.key === "Escape" && setRenaming(null)}
              />
            ) : (
              <span className={s.hidden ? "cs-name cs-name--hidden" : "cs-name"}>
                {s.name}
                {s.hidden && <span className="cs-state"> · Hidden</span>}
              </span>
            )}
            <span className="cs-actions">
              <Button size="small" type="text" icon={<ArrowUpOutlined />} aria-label={`Move ${s.name} up`} disabled={busy || i === 0}
                onClick={() => run(() => orderStages(reorderStages(stages, s.id, -1)))} />
              <Button size="small" type="text" icon={<ArrowDownOutlined />} aria-label={`Move ${s.name} down`}
                disabled={busy || i === sorted.length - 1} onClick={() => run(() => orderStages(reorderStages(stages, s.id, 1)))} />
              {renaming?.id === s.id ? (
                <Button size="small" type="link" disabled={busy}
                  onClick={async () => (await run(() => updateStage(s.id, { name: renaming.name }))) && setRenaming(null)}>
                  Save
                </Button>
              ) : (
                <Button size="small" type="link" onClick={() => setRenaming({ id: s.id, name: s.name })}>Rename</Button>
              )}
              <Button size="small" type="link" disabled={busy} onClick={() => run(() => updateStage(s.id, { hidden: !s.hidden }))}>
                {s.hidden ? "Show" : "Hide"}
              </Button>
            </span>
          </li>
        ))}
      </ol>
      <div className="cs-add">
        <Input size="small" placeholder="New stage name" aria-label="New stage name" maxLength={60} value={adding}
          onChange={(e) => setAdding(e.target.value)}
          onPressEnter={async () => adding.trim() && (await run(() => addStage(adding.trim()))) && setAdding("")} />
        <Button size="small" icon={<PlusOutlined />} disabled={busy || !adding.trim()}
          onClick={async () => (await run(() => addStage(adding.trim()))) && setAdding("")}>
          Add stage
        </Button>
      </div>
    </Drawer>
  );
}
