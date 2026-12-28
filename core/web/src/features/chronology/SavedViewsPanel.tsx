import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, Button, Input, Modal, Space } from "antd";
import { useState } from "react";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PageTabs } from "@caseorg/ui/shell/PageHeader";
import { gridApi, viewsKey } from "./gridApi";
import { BUILT_IN, definitionOf, viewActions, type GridState, type SavedView } from "./gridModel";

/** Saved views of the chronology grid as view tabs with what each would show (starred first), and the "Save view
 * changes / Save as new / Discard" bar while the grid differs from the open view. Views are personal and sync to the
 * owner's devices. */
export function SavedViewsTabs({ code, views, counts, total, active, builtIn, builtInCounts, state, onOpen, onBuiltIn, onDiscard }: {
  code: string;
  views: SavedView[];
  counts: Record<number, number>;
  total: number;
  active: SavedView | undefined;
  /** The ready-made view now open (Disputed, No source yet). */
  builtIn?: string;
  builtInCounts: Record<string, number>;
  state: GridState;
  onBuiltIn: (key: string) => void;
  onOpen: (view: SavedView | undefined) => void;
  onDiscard: () => void;
}) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [naming, setNaming] = useState<{ mode: "new" | "rename"; view?: SavedView } | null>(null);
  const [name, setName] = useState("");
  const done = () => qc.invalidateQueries({ queryKey: viewsKey(code) });
  const fail = (e: Error) => message.error(e.message);

  const save = useMutation({
    mutationFn: (view: SavedView) => gridApi.updateView(code, view, { definition: definitionOf(state, view.starred) }),
    onSuccess: (view) => { message.success(`Saved “${view.name}”.`); onOpen(view); },
    onError: fail, onSettled: done,
  });
  const create = useMutation({
    mutationFn: (title: string) => gridApi.createView(code, title, definitionOf(state)),
    onSuccess: (view) => {
      setNaming(null);
      message.success(`Saved as “${view.name}”.`);
      // Changes made on "All events" now live in the new view; "All events" goes back to showing every event.
      if (!active) onDiscard();
      onOpen(view);
    },
    onError: fail, onSettled: done,
  });
  const rename = useMutation({
    mutationFn: ({ view, title }: { view: SavedView; title: string }) => gridApi.updateView(code, view, { name: title }),
    onSuccess: (view) => { setNaming(null); if (active?.id === view.id) onOpen(view); },
    onError: fail, onSettled: done,
  });
  const star = useMutation({
    mutationFn: (view: SavedView) => gridApi.updateView(code, view, {
      definition: { ...view.definition, starred: !view.starred },
    }),
    onError: fail, onSettled: done,
  });
  const remove = useMutation({
    mutationFn: (view: SavedView) => gridApi.deleteView(code, view.id),
    onSuccess: (_, view) => { if (active?.id === view.id) onOpen(undefined); },
    onError: fail, onSettled: done,
  });

  const found = viewActions(active, state);
  const actions = builtIn && !active ? { ...found, discard: false } : found;
  const busy = save.isPending || create.isPending;
  const byKey = (key: string) => views.find((v) => String(v.id) === key);
  const confirmDelete = (view: SavedView) => Modal.confirm({
    title: `Delete the view “${view.name}”?`, content: "The events are not changed. Only the saved filters and columns go.",
    okText: "Delete view", onOk: () => remove.mutateAsync(view),
  });

  return (
    <>
      <PageTabs><ViewTabs label="Chronology views" controls="chronology-grid"
        active={active ? String(active.id) : builtIn ?? "all"}
        tabs={[
          { key: "all", label: "All events", count: total },
          ...BUILT_IN.map((b) => ({ key: b.key, label: b.label, count: builtInCounts[b.key] })),
          ...views.map((v) => ({ key: String(v.id), label: v.name, count: counts[v.id], starred: v.starred, editable: true })),
        ]}
        onSelect={(key) => (BUILT_IN.some((b) => b.key === key) ? onBuiltIn(key) : onOpen(byKey(key)))}
        onStar={(key) => { const v = byKey(key); if (v && !star.isPending) star.mutate(v); }}
        onRename={(key) => { const v = byKey(key); if (v) { setName(v.name); setNaming({ mode: "rename", view: v }); } }}
        onDelete={(key) => { const v = byKey(key); if (v) confirmDelete(v); }}
        onSaveView={actions.saveAsNew && !actions.discard && !busy
          ? () => { setName(""); setNaming({ mode: "new" }); } : undefined} /></PageTabs>
      {actions.discard && (
        <div className="chr-view-save" role="group" aria-label="Changes to this view">
          {actions.discard && <span className="muted">Changed from {active ? `“${active.name}”` : "all events"}.</span>}
          <Space wrap size={6}>
            {actions.saveChanges && active && (
              <Button size="small" type="primary" loading={save.isPending} disabled={busy} onClick={() => save.mutate(active)}>
                Save view changes
              </Button>
            )}
            <Button size="small" disabled={busy} onClick={() => { setName(""); setNaming({ mode: "new" }); }}>Save as new…</Button>
            {actions.discard && <Button size="small" type="link" disabled={busy} onClick={onDiscard}>Discard</Button>}
          </Space>
        </div>
      )}
      <Modal open={!!naming} destroyOnHidden title={naming?.mode === "rename" ? "Rename view" : "Save as a new view"}
        okText="Save" okButtonProps={{ disabled: !name.trim() || name.trim().length > 80, loading: create.isPending || rename.isPending }}
        onCancel={() => setNaming(null)}
        onOk={() => naming?.mode === "rename" && naming.view
          ? rename.mutate({ view: naming.view, title: name.trim() }) : create.mutate(name.trim())}>
        <label className="field-label" htmlFor="chr-view-name">Name</label>
        <Input id="chr-view-name" autoFocus maxLength={80} value={name} onChange={(e) => setName(e.target.value)}
          onPressEnter={() => name.trim() && (naming?.mode === "rename" && naming.view
            ? rename.mutate({ view: naming.view, title: name.trim() }) : create.mutate(name.trim()))} />
        <p className="note">Saves the filters, columns, order and row height. Only you see your views.</p>
      </Modal>
    </>
  );
}
