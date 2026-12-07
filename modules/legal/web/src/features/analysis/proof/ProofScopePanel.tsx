import { AimOutlined, DeleteOutlined, EditOutlined, SaveOutlined } from "@ant-design/icons";
import { Button, Checkbox, Input, Popconfirm, Segmented, Select } from "antd";
import { useState } from "react";
import type { ClaimRow } from "@caseorg/api-client/api";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { copyItem, tidy, useMenuKit } from "../../claims/menuKit";
import type { ArgumentRow } from "../../claims/legalApi";
import { TextAction } from "../../claims/ui";
import type { ElementRow } from "../api";
import { DEPTH_MAX, DEPTH_MIN, type LayoutDirection, type ProofRequest, type ProofView, type ScopeKind } from "./api";
import { sideWords } from "./nodes";

export interface StepRow {
  local_id: string;
  node: string; // "inference:<id>"
  text: string;
  flags: number;
}

interface Props {
  req: ProofRequest;
  claim?: string;
  claims?: ClaimRow[];
  elements?: ElementRow[];
  args?: ArgumentRow[];
  steps?: StepRow[];
  stepsNote?: string;
  onMap: Set<string>;
  selected: string | null;
  onClaim: (claim: string | undefined) => void;
  onScope: (kind: ScopeKind, id: string) => void;
  onSelectNode: (id: string) => void;
  onChallenges: (on: boolean) => void;
  onDepth: (d: number) => void;
  onDirection: (d: LayoutDirection) => void;
  views?: ProofView[];
  viewId?: number;
  saving: boolean;
  onOpenView: (v: ProofView) => void;
  onCloseView: () => void;
  onSaveView: (name?: string) => void;
  onRenameView: (v: ProofView, name: string) => void;
  onDeleteView: (v: ProofView) => void;
}

const is = (req: ProofRequest, kind: ScopeKind, id: string | number) => req.scope?.kind === kind && req.scope.id === String(id);

/** Left panel: allegation → its elements, arguments and reasoning steps; display options; saved proof views. */
export function ProofScopePanel(p: Props) {
  const { req } = p;
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const stepMenu = (s: StepRow) =>
    bind(() =>
      tidy([
        p.onMap.has(s.node) && { key: "select", label: "Select on the map", onSelect: () => p.onSelectNode(s.node) },
        {
          key: "only",
          label: "Show only this step",
          icon: <AimOutlined />,
          onSelect: () => p.onScope("inference", s.local_id),
        },
        { type: "divider" },
        copyItem(kit, "copy-id", `Copy ${s.local_id}`, s.local_id),
        copyItem(kit, "copy-text", "Copy step", `${s.local_id} · ${s.text}`),
      ]),
    );
  const ours = (p.args ?? []).filter((a) => a.side !== "opposing");
  const opposing = (p.args ?? []).filter((a) => a.side === "opposing");
  return (
    <div className="mp-filters pf-scope">
      <PanelSection title="Allegation">
        <div className="an-pad mp-field">
          <Select
            size="small"
            showSearch
            optionFilterProp="label"
            placeholder="Choose an allegation"
            aria-label="Allegation"
            style={{ width: "100%" }}
            value={p.claim ?? null}
            onChange={(v: string | null) => p.onClaim(v ?? undefined)}
            options={(p.claims ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
          />
        </div>
        {p.claim && (
          <ListRow
            selected={is(req, "claim", p.claim)}
            title="Whole allegation"
            meta={<span className="id">{p.claim}</span>}
            onClick={() => p.onScope("claim", p.claim!)}
          />
        )}
      </PanelSection>

      {p.claim && (
        <PanelSection title="Elements" count={p.elements?.length}>
          {(p.elements ?? []).length === 0 && <div className="an-pad an-none">No elements on this allegation.</div>}
          {(p.elements ?? []).map((e) => (
            <ListRow
              key={e.id}
              selected={is(req, "element", e.id)}
              title={e.label}
              meta="Element"
              onClick={() => p.onScope("element", String(e.id))}
            />
          ))}
        </PanelSection>
      )}

      {p.claim && (
        <PanelSection title="Arguments" count={p.args?.length}>
          {(p.args ?? []).length === 0 && <div className="an-pad an-none">No arguments on this allegation.</div>}
          {[...ours, ...opposing].map((a) => (
            <ListRow
              key={a.id}
              selected={is(req, "argument", a.id)}
              title={a.title}
              meta={sideWords(a.side) ?? a.side_label}
              onClick={() => p.onScope("argument", String(a.id))}
            />
          ))}
        </PanelSection>
      )}

      {p.claim && (
        <PanelSection title="Reasoning steps" count={p.steps?.length}>
          {p.stepsNote && <div className="an-pad an-none">{p.stepsNote}</div>}
          {!p.stepsNote && (p.steps ?? []).length === 0 && (
            <div className="an-pad an-none">No reasoning steps on this allegation yet.</div>
          )}
          {menu}
          {(p.steps ?? []).map((s) => (
            <div key={s.local_id} className="mp-view-row" {...stepMenu(s)}>
              <ListRow
                selected={p.selected === s.node || is(req, "inference", s.local_id)}
                title={
                  <>
                    <span className="id">{s.local_id}</span> {s.text}
                  </>
                }
                meta={s.flags ? `Review: ${s.flags} ${s.flags === 1 ? "prompt" : "prompts"}` : "No prompts"}
                onClick={() => (p.onMap.has(s.node) ? p.onSelectNode(s.node) : p.onScope("inference", s.local_id))}
              />
              <span className="mp-view-acts">
                <TextAction
                  icon={<AimOutlined />}
                  aria-label={`Show only ${s.local_id} and its neighbourhood`}
                  title="Show only this step"
                  onClick={() => p.onScope("inference", s.local_id)}
                />
              </span>
            </div>
          ))}
        </PanelSection>
      )}

      <PanelSection title="Display">
        <div className="an-pad mp-field">
          <Checkbox checked={req.challenges} onChange={(e) => p.onChallenges(e.target.checked)}>
            Show challenges
          </Checkbox>
          <span className="cl-meta" id="pf-depth-label">
            Chain depth (steps used as premises; 0 = none)
          </span>
          <Segmented
            size="small"
            aria-labelledby="pf-depth-label"
            value={req.depth}
            onChange={(v) => p.onDepth(Number(v))}
            options={Array.from({ length: DEPTH_MAX - DEPTH_MIN + 1 }, (_, i) => ({ value: DEPTH_MIN + i, label: String(DEPTH_MIN + i) }))}
          />
          <span className="cl-meta" id="pf-dir-label">
            Layout direction
          </span>
          <Segmented
            size="small"
            aria-labelledby="pf-dir-label"
            value={req.direction}
            onChange={(v) => p.onDirection(v as LayoutDirection)}
            options={[
              { value: "DOWN", label: "Down" },
              { value: "RIGHT", label: "Right" },
            ]}
          />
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
  const canSave = !!req.scope;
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
    <PanelSection title="Saved proof views" count={views?.length}>
      {menu}
      {(views ?? []).length === 0 && <div className="an-pad an-none">No saved proof views in this case.</div>}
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
        <p className="an-note">A proof view stores the scope, display options and where you placed boxes, never the reasoning itself.</p>
      </div>
    </PanelSection>
  );
}
