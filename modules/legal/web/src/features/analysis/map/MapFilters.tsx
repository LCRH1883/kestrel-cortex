import { CloseOutlined, DeleteOutlined, EditOutlined, SaveOutlined } from "@ant-design/icons";
import { Button, Checkbox, Input, Popconfirm, Segmented, Select } from "antd";
import { useState } from "react";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { TextAction } from "../../claims/ui";
import type { EdgeFamily, GraphNode, GraphRequest, GraphView } from "../api";
import { FAMILIES } from "./model";

interface Props {
  selected?: string;
  onSelectNode: (id: string) => void;
  req: GraphRequest;
  onChange: (req: GraphRequest) => void;
  nodes: Map<string, GraphNode>;
  /** Incidents of this case and of compared cases: value incident:{id}. */
  incidents: { value: string; label: string }[];
  views?: GraphView[];
  viewId?: number;
  saving: boolean;
  onOpenView: (v: GraphView) => void;
  onCloseView: () => void;
  onSaveView: (name?: string) => void;
  onRenameView: (v: GraphView, name: string) => void;
  onDeleteView: (v: GraphView) => void;
}

/** Left panel: starting points, filters and saved views (compared cases are in the analysis tab bar). */
export function MapFilters(p: Props) {
  const { req, onChange } = p;
  const set = (changes: Partial<GraphRequest>) => onChange({ ...req, ...changes });
  const families: EdgeFamily[] = req.families.length ? req.families : FAMILIES.map((f) => f.value);
  const rootLabel = (id: string) => {
    const n = p.nodes.get(id);
    if (n) return n.label;
    return p.incidents.find((i) => i.value === id)?.label ?? id;
  };
  return (
    <div className="mp-filters">
      <PanelSection title="Starting points" count={req.roots.length}>
        {req.roots.map((r) => (
          <div key={r} className="mp-view-row">
            <ListRow
              selected={p.selected === r}
              title={rootLabel(r)}
              meta={<span className="mono">{r.split(":")[0]}</span>}
              onClick={() => p.onSelectNode(r)}
            />
            <span className="mp-view-acts">
              <TextAction
                icon={<CloseOutlined />}
                aria-label={`Remove starting point ${rootLabel(r)}`}
                onClick={() => set({ roots: req.roots.filter((x) => x !== r) })}
              />
            </span>
          </div>
        ))}
        <div className="an-pad">
          <Select
            size="small"
            showSearch
            optionFilterProp="label"
            placeholder="Add an incident"
            aria-label="Add an incident as a starting point"
            style={{ width: "100%" }}
            value={null}
            notFoundContent="No incidents in this case"
            options={p.incidents.filter((i) => !req.roots.includes(i.value))}
            onChange={(v: string | null) => v && set({ roots: [...req.roots, v] })}
          />
          <p className="an-note">Or select a record on the map and choose Expand.</p>
        </div>
      </PanelSection>

      <PanelSection title="Filters">
        <div className="an-pad mp-field">
          <span className="cl-meta" id="mp-depth-label">
            Steps from the starting points
          </span>
          <Segmented
            size="small"
            aria-labelledby="mp-depth-label"
            value={req.depth}
            onChange={(v) => set({ depth: Number(v) })}
            options={[1, 2, 3].map((d) => ({ value: d, label: String(d) }))}
          />
          <span className="cl-meta" id="mp-review-label">
            Review
          </span>
          <Segmented
            size="small"
            aria-labelledby="mp-review-label"
            value={req.review}
            onChange={(v) => set({ review: v as GraphRequest["review"] })}
            options={[
              { value: "all", label: "All" },
              { value: "reviewed", label: "Reviewed only" },
            ]}
          />
          <Checkbox
            checked={req.include_rejected}
            disabled={req.review === "reviewed"}
            onChange={(e) => set({ include_rejected: e.target.checked })}
          >
            Show rejected connections
          </Checkbox>
          <fieldset className="mp-families">
            <legend className="cl-meta">Kinds of connection</legend>
            {FAMILIES.map((f) => {
              const on = families.includes(f.value);
              return (
                <Checkbox
                  key={f.value}
                  checked={on}
                  disabled={on && families.length === 1}
                  onChange={(e) => {
                    const next = e.target.checked ? [...families, f.value] : families.filter((x) => x !== f.value);
                    set({ families: next.length === FAMILIES.length ? [] : FAMILIES.map((x) => x.value).filter((v) => next.includes(v)) });
                  }}
                >
                  {f.label}
                </Checkbox>
              );
            })}
          </fieldset>
        </div>
      </PanelSection>

      <SavedViews {...p} />
    </div>
  );
}

function SavedViews({ views, viewId, saving, req, onOpenView, onCloseView, onSaveView, onRenameView, onDeleteView }: Props) {
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const [renaming, setRenaming] = useState<number | null>(null);
  const [rename, setRename] = useState("");
  const current = views?.find((v) => v.id === viewId);
  const canSave = req.roots.length > 0;
  return (
    <PanelSection title="Saved views" count={views?.length}>
      {(views ?? []).length === 0 && <div className="an-pad an-none">No saved views in this case.</div>}
      {(views ?? []).map((v) =>
        renaming === v.id ? (
          <form
            key={v.id}
            className="an-pad mp-inline"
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
      <div className="an-pad">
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
        <p className="an-note">A view stores the filters and where you placed records, never the records themselves.</p>
      </div>
    </PanelSection>
  );
}
