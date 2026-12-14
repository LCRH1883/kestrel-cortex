import { EditOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { refreshCase } from "../refresh";
import { Alert, Button, Form, Modal, Select, Skeleton } from "antd";
import { useEffect, useState } from "react";
import { api, ApiError, type ClaimSide, type Joinder, type Proceeding } from "@caseorg/api-client/api";
import { groupsApi, groupsQueryKey, type PartySelection } from "@caseorg/ui/parties/api";
import { PartyPicker } from "@caseorg/ui/parties/PartyPicker";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { AddPartyModal } from "./AddPartyModal";
import { JOINDER_OPTIONS } from "./sides";
import "./sides.css";

/** One side of a claim or relief item. `joinder` false hides the joinder choice for that side. */
export interface SideDef<K extends string = string> {
  key: K;
  label: string;
  /** Role suggested when adding a new party from this side. */
  role: string;
  joinder: boolean;
}

export type SideDraft = PartySelection & { joinder: Joinder };

const JOINDER_LABEL = Object.fromEntries(JOINDER_OPTIONS.map((o) => [o.value, o.label]));

/**
 * The "Parties" panel of a claim or relief item: each side's groups (with their current members) and
 * parties chosen on their own, and an editor using the party picker.
 */
export function PartySidesSection<K extends string>({
  code,
  title,
  defs,
  sides,
  onSave,
  onSaved,
}: {
  code: string;
  /** Dialog title, e.g. "Parties to A1". */
  title: string;
  defs: SideDef<K>[];
  sides: Record<K, ClaimSide>;
  /** Save one side. Called once per side, in order. */
  onSave: (key: K, body: SideDraft) => Promise<unknown>;
  onSaved: () => Promise<unknown>;
}) {
  const [editing, setEditing] = useState(false);
  return (
    <PanelSection
      title="Parties"
      extra={<Button size="small" type="text" icon={<EditOutlined />} aria-label="Edit parties" onClick={() => setEditing(true)} />}
    >
      {defs.map((d) => (
        <SideView key={d.key} label={d.label} side={sides[d.key]} showJoinder={d.joinder} />
      ))}
      <PartySidesModal
        code={code}
        title={title}
        defs={defs}
        sides={sides}
        open={editing}
        onClose={() => setEditing(false)}
        onSave={onSave}
        onSaved={onSaved}
      />
    </PanelSection>
  );
}

export function SideView({ label, side, showJoinder = true }: { label: string; side: ClaimSide; showJoinder?: boolean }) {
  const groups = new Map<number, { name: string; members: ClaimSide["covered"] }>();
  const own = side.covered.filter((c) => !c.via_group);
  for (const c of side.covered) {
    if (!c.via_group) continue;
    const g = groups.get(c.via_group.id) ?? { name: c.via_group.name, members: [] };
    g.members.push(c);
    groups.set(c.via_group.id, g);
  }
  // A chosen group with no current members still shows.
  for (const id of side.group_ids) if (!groups.has(id)) groups.set(id, { name: "A group", members: [] });
  return (
    <div className="side">
      <div className="side-label">
        {label}
        {showJoinder && side.joinder !== "not_stated" && (
          <span className="muted"> · {JOINDER_LABEL[side.joinder].toLowerCase()}</span>
        )}
      </div>
      {side.covered.length === 0 && side.group_ids.length === 0 && <div className="muted">Nobody chosen yet.</div>}
      <ul className="side-list">
        {[...groups.entries()].map(([id, g]) => (
          <li key={`g${id}`}>
            {g.name} <span className="muted">(group)</span>
            <ul>
              {g.members.length === 0 && <li className="muted">No members now</li>}
              {g.members.map((m) => (
                <li key={m.id}>
                  {m.name} <span className="muted">· {m.role_label}</span>
                  {m.added_after_selection && <span className="side-flag"> · joined the group after it was chosen here</span>}
                </li>
              ))}
            </ul>
          </li>
        ))}
        {own.map((m) => (
          <li key={m.id}>
            {m.name} <span className="muted">· {m.role_label}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function PartySidesModal<K extends string>({
  code,
  title,
  defs,
  sides,
  open,
  onClose,
  onSave,
  onSaved,
}: {
  code: string;
  title: string;
  defs: SideDef<K>[];
  sides: Record<K, ClaimSide>;
  open: boolean;
  onClose: () => void;
  onSave: (key: K, body: SideDraft) => Promise<unknown>;
  onSaved: () => Promise<unknown>;
}) {
  const qc = useQueryClient();
  const [draft, setDraft] = useState<Record<K, SideDraft> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState<K | null>(null);
  const proceeding = useQuery({
    queryKey: ["proceeding", code],
    queryFn: () => api<Proceeding>(`proceedings/${encodeURIComponent(code)}`),
    enabled: open,
  });
  const groups = useQuery({ queryKey: groupsQueryKey(code), queryFn: () => groupsApi.list(code), enabled: open });

  useEffect(() => {
    if (!open) return;
    setError(null);
    setDraft(
      Object.fromEntries(
        defs.map((d) => [d.key, { party_ids: sides[d.key].party_ids, group_ids: sides[d.key].group_ids, joinder: sides[d.key].joinder }]),
      ) as Record<K, SideDraft>,
    );
  }, [open, sides, defs]);

  const save = useMutation({
    mutationFn: async (d: Record<K, SideDraft>) => {
      for (const def of defs) await onSave(def.key, d[def.key]);
    },
    onSuccess: async () => {
      await Promise.all([onSaved(), qc.invalidateQueries({ queryKey: groupsQueryKey(code) })]);
      onClose();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not save."),
  });

  const loading = proceeding.isPending || groups.isPending || !draft;
  const set = (key: K, v: Partial<SideDraft>) => setDraft((d) => (d ? { ...d, [key]: { ...d[key], ...v } } : d));

  return (
    <Modal
      open={open}
      title={title}
      okText="Save"
      onOk={() => draft && save.mutate(draft)}
      onCancel={onClose}
      confirmLoading={save.isPending}
      destroyOnHidden
      width={640}
    >
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      {loading ? (
        <Skeleton active />
      ) : (
        <Form layout="vertical" size="small" name="party-sides">
          {defs.map((d) => (
            <div key={d.key} className="side-edit">
              <Form.Item label={d.label} style={{ marginBottom: 8 }}>
                <PartyPicker
                  label={d.label}
                  groups={groups.data ?? []}
                  parties={proceeding.data?.parties ?? []}
                  value={draft[d.key]}
                  onChange={(v) => set(d.key, v)}
                  onAddParty={() => setAdding(d.key)}
                />
              </Form.Item>
              {d.joinder && (
                <Form.Item label="How they are joined" htmlFor={`party-sides-joinder-${d.key}`}>
                  <Select
                    id={`party-sides-joinder-${d.key}`}
                    style={{ maxWidth: 260 }}
                    options={JOINDER_OPTIONS}
                    value={draft[d.key].joinder}
                    onChange={(joinder) => set(d.key, { joinder })}
                  />
                </Form.Item>
              )}
            </div>
          ))}
        </Form>
      )}
      <AddPartyModal
        code={code}
        open={adding !== null}
        defaultRole={defs.find((d) => d.key === adding)?.role}
        onClose={() => setAdding(null)}
        onAdded={async (id) => {
          const key = adding;
          await Promise.all([proceeding.refetch(), groups.refetch(), refreshCase(qc, code, "parties")]);
          if (key) setDraft((d) => (d ? { ...d, [key]: { ...d[key], party_ids: [...d[key].party_ids, id] } } : d));
          setAdding(null);
        }}
      />
    </Modal>
  );
}
