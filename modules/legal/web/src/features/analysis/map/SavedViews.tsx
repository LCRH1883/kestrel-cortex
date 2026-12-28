import { DeleteOutlined, EditOutlined, SaveOutlined } from "@caseorg/ui/icons";
import { Button, Input, Popconfirm } from "antd";
import { useState } from "react";
import { DisplayGroup } from "@caseorg/core-web/features/chronology/viewBar";
import { ListRow } from "@caseorg/ui/shell/parts";
import { TextAction } from "../../claims/ui";
import type { GraphView } from "../api";

export interface SavedViewsProps {
  views?: GraphView[];
  viewId?: number;
  saving: boolean;
  /** There is something to save: at least one starting point. */
  canSave: boolean;
  onOpenView: (v: GraphView) => void;
  onCloseView: () => void;
  onSaveView: (name?: string) => void;
  onRenameView: (v: GraphView, name: string) => void;
  onDeleteView: (v: GraphView) => void;
}

/** Saved views of the map: open, rename, delete, and save the filters and positions as they are now. */
export function SavedViews({ views, viewId, saving, canSave, onOpenView, onCloseView, onSaveView, onRenameView, onDeleteView }: SavedViewsProps) {
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const [renaming, setRenaming] = useState<number | null>(null);
  const [rename, setRename] = useState("");
  const current = views?.find((v) => v.id === viewId);
  return (
    <DisplayGroup title="Saved views" note="A view stores the filters and where you placed records, never the records themselves.">
      {(views ?? []).length === 0 && <div className="vb-note">No saved views in this case.</div>}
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
          <div key={v.id} className="mp-view-row">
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
      </div>
    </DisplayGroup>
  );
}
