import { DeleteOutlined, DisplayIcon, EditOutlined, SaveOutlined } from "@caseorg/ui/icons";
import { Button, Checkbox, Input, Popconfirm, Popover, Radio, Select } from "antd";
import { useState } from "react";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow } from "@caseorg/ui/shell/parts";
import { copyItem, tidy, useMenuKit } from "../../claims/menuKit";
import { TextAction } from "../../claims/ui";
import { DEPTH_MAX, DEPTH_MIN, type LayoutDirection, type ProofRequest, type ProofView } from "./api";
import type { ProofViews } from "./useProofViews";

/** "Display": what the map draws, which way it runs, and the saved proof views. */
export function ProofDisplay({ req, views, onChallenges, onDepth, onDirection }: {
  req: ProofRequest;
  views: ProofViews;
  onChallenges: (on: boolean) => void;
  onDepth: (d: number) => void;
  onDirection: (d: LayoutDirection) => void;
}) {
  return (
    <Popover trigger="click" placement="bottomRight" content={
      <div className="pf-display">
        <Checkbox checked={req.challenges} onChange={(e) => onChallenges(e.target.checked)}>Show challenges</Checkbox>
        <label className="pf-display-row">
          <span>Chain depth</span>
          <Select size="small" aria-label="Chain depth" value={req.depth} onChange={onDepth} title="How many steps back a step that is itself a premise is followed"
            options={Array.from({ length: DEPTH_MAX - DEPTH_MIN + 1 }, (_, i) => DEPTH_MIN + i).map((d) => ({
              value: d, label: d === 0 ? "None" : d === 1 ? "1 step back" : `${d} steps back`,
            }))} />
        </label>
        <div className="pf-display-row">
          <span id="pf-dir-label">Layout direction</span>
          <Radio.Group aria-labelledby="pf-dir-label" value={req.direction} onChange={(e) => onDirection(e.target.value as LayoutDirection)}
            options={[{ value: "DOWN", label: "Down" }, { value: "RIGHT", label: "Right" }]} />
        </div>
        <SavedViews v={views} canSave={!!req.scope} />
      </div>
    }>
      <Button type="text" className="pf-save" title="Display" icon={<DisplayIcon />}>Display</Button>
    </Popover>
  );
}

function SavedViews({ v: { views, viewId, saving, open: onOpenView, close: onCloseView, save: onSaveView, rename: onRenameView, remove: onDeleteView }, canSave }: { v: ProofViews; canSave: boolean }) {
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const [renaming, setRenaming] = useState<number | null>(null);
  const [rename, setRename] = useState("");
  const current = views?.find((v) => v.id === viewId);
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const viewMenu = (v: ProofView) =>
    bind(() =>
      tidy([
        { key: "open", label: "Open view", onSelect: () => onOpenView(v) },
        {
          key: "rename",
          label: "Rename…",
          icon: <EditOutlined />,
          onSelect: () => {
            setRenaming(v.id);
            setRename(v.name);
          },
        },
        { type: "divider" },
        copyItem(kit, "copy-name", "Copy name", v.name),
        { type: "divider" },
        {
          key: "delete",
          label: "Delete view…",
          icon: <DeleteOutlined />,
          danger: true,
          onSelect: () =>
            kit.confirm({
              title: `Delete the view “${v.name}”?`,
              content: "Records are not changed.",
              okText: "Delete",
              onOk: () => onDeleteView(v),
            }),
        },
      ]),
    );
  return (
    <section className="pf-views" aria-label="Saved proof views">
      <h3>Saved proof views</h3>
      {menu}
      {(views ?? []).length === 0 && <p className="an-none">No saved proof views in this case.</p>}
      {(views ?? []).map((v) =>
        renaming === v.id ? (
          <form
            key={v.id}
            className="mp-inline"
            onSubmit={(e) => {
              e.preventDefault();
              if (rename.trim()) onRenameView(v, rename.trim());
              setRenaming(null);
            }}
          >
            <Input size="small" aria-label="View name" value={rename} autoFocus onChange={(e) => setRename(e.target.value)} />
            <Button size="small" htmlType="submit">
              Rename
            </Button>
            <Button size="small" type="text" onClick={() => setRenaming(null)}>
              Cancel
            </Button>
          </form>
        ) : (
          <div key={v.id} className="mp-view-row" {...viewMenu(v)}>
            <ListRow selected={v.id === viewId} title={v.name} onClick={() => onOpenView(v)} />
            <span className="mp-view-acts">
              <TextAction
                icon={<EditOutlined />}
                aria-label={`Rename ${v.name}`}
                onClick={() => {
                  setRenaming(v.id);
                  setRename(v.name);
                }}
              />
              <Popconfirm title={`Delete the view “${v.name}”?`} description="Records are not changed." okText="Delete"
                onConfirm={() => onDeleteView(v)}>
                <TextAction icon={<DeleteOutlined />} aria-label={`Delete ${v.name}`} />
              </Popconfirm>
            </span>
          </div>
        ),
      )}
      <div>
        {naming ? (
          <form
            className="mp-inline"
            onSubmit={(e) => {
              e.preventDefault();
              if (!name.trim()) return;
              onSaveView(name.trim());
              setNaming(false);
              setName("");
            }}
          >
            <Input size="small" aria-label="New view name" placeholder="View name" value={name} autoFocus
              onChange={(e) => setName(e.target.value)} />
            <Button size="small" type="primary" htmlType="submit" loading={saving}>
              Save
            </Button>
            <Button size="small" type="text" onClick={() => setNaming(false)}>
              Cancel
            </Button>
          </form>
        ) : (
          <div className="an-actions">
            {current && (
              <TextAction icon={<SaveOutlined />} disabled={saving || !canSave} onClick={() => onSaveView()}>
                Save “{current.name}”
              </TextAction>
            )}
            <TextAction icon={<SaveOutlined />} disabled={saving || !canSave} onClick={() => setNaming(true)}>
              {current ? "Save as new view" : "Save view"}
            </TextAction>
            {current && <TextAction onClick={onCloseView}>Close view</TextAction>}
          </div>
        )}
        <p className="an-note">A proof view stores the scope, display options and where you placed boxes, never the reasoning itself.</p>
      </div>
    </section>
  );
}
