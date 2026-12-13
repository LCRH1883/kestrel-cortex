import { CheckOutlined, DeleteOutlined, ForkOutlined, QuestionCircleOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Popconfirm, Select, Skeleton } from "antd";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { runSearch } from "@caseorg/core-web/features/search/searchApi";
import { PanelSection } from "@caseorg/ui/shell/parts";
import type { ItemRef, OriginCandidate, OriginGroup, OriginStatus } from "../insights/types";
import { errorText, gapsApi, gapsKeys } from "./api";

const STATUS_OPTIONS: { value: OriginStatus; label: string }[] = [
  { value: "proposed", label: "Proposed (not reviewed; counted separately)" },
  { value: "reviewed", label: "Reviewed: one origin (counted once)" },
  { value: "independent", label: "Reviewed: independent (counted separately)" },
];

const REASON_WORDS: Record<OriginCandidate["reason"], string> = {
  identical_bytes: "Identical bytes",
  repeated_attachment: "Repeated attachment",
  quoted_message: "Quoted or forwarded message",
  same_family: "Same family",
};

function StatusText({ g }: { g: OriginGroup }) {
  const icon =
    g.review_status === "reviewed" ? <CheckOutlined aria-hidden /> : g.review_status === "independent" ? <ForkOutlined aria-hidden /> : <QuestionCircleOutlined aria-hidden />;
  return (
    <span className={`gp-origin-status gp-origin-${g.review_status}`}>
      {icon} {g.review_label}
    </span>
  );
}

/**
 * "Source origins": groups of evidence items reviewed as one origin (or as independent), and
 * candidates the workspace found from bytes and families. Grouping never merges, hides or removes any item or use;
 * it only changes how origins are counted. Proposed groups merge nothing until reviewed.
 */
export function OriginsPane({ code, focusKey, focusGroup = null }: { code: string; focusKey: string | null; focusGroup?: string | null }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const origins = useQuery({
    queryKey: gapsKeys.origins(code),
    queryFn: ({ signal }) => gapsApi.origins(code, signal),
    staleTime: 0,
    gcTime: 0,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 1,
  });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: gapsKeys.all(code) });
    qc.invalidateQueries({ queryKey: ["matrix", code] });
  };
  const onError = (e: Error) => {
    if (e instanceof ApiError && e.status === 409 && e.data?.code === "stale_revision") {
      message.warning("This origin group changed elsewhere. The latest version is shown; try again.");
      refresh();
      return;
    }
    message.error(errorText(e, "source origins"));
  };

  // Items the pane knows by id (from candidates and groups): the add-member picker offers these before a search.
  const knownItems = useMemo(() => {
    const m = new Map<number, ItemRef>();
    for (const c of origins.data?.candidates ?? []) for (const i of c.items) m.set(i.id, i);
    for (const g of origins.data?.groups ?? []) for (const mem of g.members) m.set(mem.item.id, mem.item);
    return [...m.values()].sort((a, b) => a.label.localeCompare(b.label));
  }, [origins.data]);

  if (origins.isPending || origins.isFetching) return <Skeleton active style={{ padding: 12 }} />;
  if (origins.isError) return <Alert type="error" showIcon banner title={errorText(origins.error, "source origins")} />;
  const { groups, candidates } = origins.data;
  return (
    <div className="gp-pane gp-origins">
      {focusKey && !candidates.some((candidate) => candidate.key === focusKey) &&
        <Alert type="info" showIcon title="This common-origin lead is no longer available." />}
      <p className="an-note an-pad">
        Origins count copies once: identical bytes are one origin, and so are items in a group reviewed as one origin.
        Grouping never merges, hides or removes an item or a use. A source count is a review aid, not evidentiary
        weight.
      </p>
      <PanelSection title="Origin groups" count={groups.length}>
        {groups.length === 0 && <div className="an-pad an-none">No origin groups yet.</div>}
        {groups.map((g) => (
          <GroupBlock key={g.id} code={code} g={g} focused={focusGroup === g.local_id} knownItems={knownItems} onChanged={refresh} onError={onError} />
        ))}
      </PanelSection>
      <PanelSection title="Possible common origins" count={candidates.length}>
        {candidates.length === 0 && <div className="an-pad an-none">None found in the reviewed material.</div>}
        {origins.data.truncated && <p className="an-pad an-note">Only the first 500 candidate leads are shown.</p>}
        {candidates.map((c) => (
          <CandidateBlock key={c.key} code={code} c={c} focused={focusKey === c.key} onChanged={refresh} onError={onError} />
        ))}
      </PanelSection>
    </div>
  );
}

function GroupBlock({
  code,
  g,
  focused,
  knownItems,
  onChanged,
  onError,
}: {
  code: string;
  g: OriginGroup;
  focused: boolean;
  knownItems: ItemRef[];
  onChanged: () => void;
  onError: (e: Error) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [label, setLabel] = useState(g.label);
  const [status, setStatus] = useState<OriginStatus>(g.review_status);
  const [basis, setBasis] = useState(g.basis);
  const [addItem, setAddItem] = useState<{ value: number; label: string } | null>(null);
  const [note, setNote] = useState("");
  const ids = { label: useId(), basis: useId(), note: useId() };
  const blockRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (focused) blockRef.current?.scrollIntoView({ block: "nearest" });
  }, [focused]);

  useEffect(() => {
    setLabel(g.label);
    setStatus(g.review_status);
    setBasis(g.basis);
  }, [g.revision, g.label, g.review_status, g.basis]);

  const save = useMutation({
    mutationFn: () =>
      gapsApi.updateOrigin(code, g.local_id, { revision: g.revision, label: label.trim(), basis: basis.trim(), review_status: status }),
    onSuccess: () => {
      setEditing(false);
      onChanged();
    },
    onError,
  });
  const remove = useMutation({ mutationFn: () => gapsApi.deleteOrigin(code, g.local_id), onSuccess: onChanged, onError });
  const add = useMutation({
    mutationFn: () => gapsApi.addMember(code, g.local_id, { item_id: addItem!.value, note: note.trim() || undefined }),
    onSuccess: () => {
      setAddItem(null);
      setNote("");
      onChanged();
    },
    onError,
  });
  const removeMember = useMutation({ mutationFn: (id: number) => gapsApi.removeMember(code, id), onSuccess: onChanged, onError });

  const memberIds = new Set(g.members.map((m) => m.item.id));
  const occurrences = g.members.reduce((a, m) => a + m.occurrences, 0);

  return (
    <div ref={blockRef} className={`gp-block${focused ? " gp-focus" : ""}`} data-origin={g.local_id} aria-current={focused ? "true" : undefined}>
      <div className="gp-block-head">
        <span className="id">{g.local_id}</span> <span className="gp-block-title">{g.label}</span>
      </div>
      <div className="gp-block-meta">
        <StatusText g={g} />
        <span className="cl-meta">
          {" "}
          · {g.members.length} {g.members.length === 1 ? "item" : "items"} · {occurrences}{" "}
          {occurrences === 1 ? "occurrence" : "occurrences"}
          {g.review_status === "reviewed" ? " · counted as 1 origin" : ""}
        </span>
      </div>
      {g.basis && <p className="gp-basis">Basis: {g.basis}</p>}
      <ul className="gp-members" aria-label={`Items in ${g.local_id}`}>
        {g.members.map((m) => (
          <li key={m.id}>
            <div className="gp-member-text">
              <span className="id">{m.item.label}</span> {m.item.title}
              <div className="cl-meta">
                {m.occurrences} {m.occurrences === 1 ? "occurrence" : "occurrences"}
                {m.note ? ` · ${m.note}` : ""}
              </div>
            </div>
            <Popconfirm
              title={`Remove ${m.item.label} from ${g.local_id}?`}
              description="The item and its uses stay; only the grouping changes."
              okText="Remove"
              onConfirm={() => removeMember.mutate(m.id)}
            >
              <Button size="small" type="text" icon={<DeleteOutlined />} aria-label={`Remove ${m.item.label} from ${g.local_id}`} />
            </Popconfirm>
          </li>
        ))}
      </ul>
      {editing ? (
        <div className="gp-form">
          <label className="gp-field">
            <span id={ids.label}>Label</span>
            <Input size="small" aria-labelledby={ids.label} value={label} onChange={(e) => setLabel(e.target.value)} />
          </label>
          <label className="gp-field">
            <span>Review</span>
            <Select size="small" aria-label="Review status" value={status} onChange={setStatus} options={STATUS_OPTIONS} />
          </label>
          <label className="gp-field">
            <span id={ids.basis}>Basis (what shows a common origin or independence)</span>
            <Input.TextArea rows={2} aria-labelledby={ids.basis} value={basis} onChange={(e) => setBasis(e.target.value)} />
          </label>
          <div className="an-actions">
            <Button size="small" type="primary" loading={save.isPending} disabled={!label.trim()} onClick={() => save.mutate()}>
              Save
            </Button>
            <Button size="small" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </div>
        </div>
      ) : (
        <div className="an-actions">
          <Button size="small" onClick={() => setEditing(true)}>
            Change review
          </Button>
          <Popconfirm
            title={`Delete ${g.local_id}?`}
            description="Only the grouping is removed; every item and use stays."
            okText="Delete"
            okButtonProps={{ danger: true }}
            onConfirm={() => remove.mutate()}
          >
            <Button size="small" type="text" danger icon={<DeleteOutlined />}>
              Delete group
            </Button>
          </Popconfirm>
        </div>
      )}
      <div className="gp-row gp-add">
        <ItemSearchSelect code={code} groupId={g.local_id} exclude={memberIds} knownItems={knownItems} value={addItem} onChange={setAddItem} />
        <Input
          size="small"
          aria-label="Note"
          placeholder="Note (optional)"
          style={{ flex: 1, minWidth: 100 }}
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
        <Button size="small" disabled={!addItem} loading={add.isPending} onClick={() => add.mutate()}>
          Add
        </Button>
      </div>
    </div>
  );
}

const itemOption = (i: { id: number; label: string; title?: string }) => ({
  value: i.id,
  label: i.title ? `${i.label} · ${i.title}` : i.label,
});

/**
 * Pick any evidence item this case may see: typing searches the case's evidence on the server (the scoped search,
 * evidence items only, debounced, one page); before typing it offers the items already listed in this pane. The
 * server checks the item again when it is added (an item this case may not see answers "not found").
 */
function ItemSearchSelect({
  code,
  groupId,
  exclude,
  knownItems,
  value,
  onChange,
}: {
  code: string;
  groupId: string;
  exclude: Set<number>;
  knownItems: ItemRef[];
  value: { value: number; label: string } | null;
  onChange: (v: { value: number; label: string } | null) => void;
}) {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => {
    const t = window.setTimeout(() => setQ(text.trim()), 300);
    return () => window.clearTimeout(t);
  }, [text]);
  const search = useQuery({
    queryKey: ["origin-item-search", code, q],
    queryFn: () => runSearch(code, q, "auto", 1, false, ["evidence_item"]),
    enabled: q.length > 0,
    staleTime: 30_000,
  });
  const typing = text.trim() !== q;
  const options = useMemo(() => {
    if (!q) return knownItems.filter((i) => !exclude.has(i.id)).map(itemOption);
    const out: { value: number; label: string }[] = [];
    for (const r of search.data?.results ?? []) {
      const id = r.kind === "evidence_item" && r.key.startsWith("item:") ? Number(r.key.slice(5)) : NaN;
      if (Number.isInteger(id) && !exclude.has(id)) out.push(itemOption({ id, label: r.label ?? "", title: r.title }));
    }
    return out;
  }, [q, knownItems, exclude, search.data]);
  const more = !!q && !!search.data?.has_more;
  const empty = !q
    ? "Type a label, title or file name to search this case's evidence."
    : typing || search.isFetching
      ? "Searching…"
      : search.isError
        ? "Search failed. Try again."
        : "No evidence item in this case matches.";
  return (
    <Select
      size="small"
      labelInValue
      allowClear
      aria-label={`Add an item to ${groupId}`}
      placeholder="Search evidence…"
      popupMatchSelectWidth={360}
      style={{ flex: 1, minWidth: 160 }}
      value={value}
      onChange={(v) => {
        onChange(v ? { value: Number(v.value), label: String(v.label) } : null);
        setText("");
      }}
      showSearch={{ filterOption: false, searchValue: text, onSearch: setText }}
      loading={search.isFetching}
      options={options}
      notFoundContent={<span className="cl-meta">{empty}</span>}
      popupRender={(menu) => (
        <>
          {menu}
          {more && options.length > 0 && <div className="cl-meta" style={{ padding: "4px 12px" }}>More items match; type more of the label or title.</div>}
        </>
      )}
    />
  );
}

function CandidateBlock({
  code,
  c,
  focused,
  onChanged,
  onError,
}: {
  code: string;
  c: OriginCandidate;
  focused: boolean;
  onChanged: () => void;
  onError: (e: Error) => void;
}) {
  const [open, setOpen] = useState(false);
  const [label, setLabel] = useState(`Common origin: ${c.items.map((i) => i.label).join(", ")}`);
  const [status, setStatus] = useState<OriginStatus>("proposed");
  const [basis, setBasis] = useState("");
  const ref = useRef<HTMLDivElement>(null);
  const ids = { label: useId(), basis: useId() };

  useEffect(() => {
    if (focused) ref.current?.scrollIntoView({ block: "nearest" });
  }, [focused]);

  const create = useMutation({
    mutationFn: () =>
      gapsApi.createOrigin(code, {
        label: label.trim(), basis: basis.trim() || undefined, review_status: status,
        item_ids: c.items.map((i) => i.id), candidate: c.key,
      }),
    onSuccess: () => {
      setOpen(false);
      onChanged();
    },
    onError,
  });

  // `group_status` is sent by the server next to `group` (not in types.ts yet): a proposed group merges nothing.
  const groupStatus = (c as OriginCandidate & { group_status?: OriginStatus | null }).group_status;
  const state = c.group
    ? groupStatus === "proposed"
      ? `In ${c.group}, proposed: not yet reviewed, counted separately`
      : groupStatus === "independent"
        ? `Reviewed in ${c.group} as independent`
        : `Covered by ${c.group}`
    : c.counted_once
      ? "Already counted once (identical bytes)"
      : "Not yet reviewed: counted separately until reviewed";

  return (
    <div ref={ref} className={`gp-block${focused ? " gp-focus" : ""}`} data-candidate={c.key} aria-current={focused ? "true" : undefined}>
      <div className="gp-block-head">
        <span className="gp-block-title">{REASON_WORDS[c.reason] ?? c.reason}</span>
        {focused && <span className="cl-meta"> · selected lead</span>}
      </div>
      <p className="gp-basis">{c.message}</p>
      <ul className="gp-members" aria-label="Items">
        {c.items.map((i) => (
          <li key={i.id}>
            <div className="gp-member-text">
              <span className="id">{i.label}</span> {i.title}
            </div>
          </li>
        ))}
      </ul>
      <div className="gp-block-meta">
        <span className="gp-origin-state">
          {(c.group && groupStatus !== "proposed") || c.counted_once ? <CheckOutlined aria-hidden /> : <QuestionCircleOutlined aria-hidden />}{" "}
          {state}
        </span>
      </div>
      {!c.group &&
        (open ? (
          <div className="gp-form">
            <label className="gp-field">
              <span id={ids.label}>Label</span>
              <Input size="small" aria-labelledby={ids.label} value={label} onChange={(e) => setLabel(e.target.value)} />
            </label>
            <label className="gp-field">
              <span>Review</span>
              <Select size="small" aria-label="Review status" value={status} onChange={setStatus} options={STATUS_OPTIONS} />
            </label>
            <label className="gp-field">
              <span id={ids.basis}>Basis</span>
              <Input.TextArea
                rows={2}
                aria-labelledby={ids.basis}
                value={basis}
                placeholder="Why these sources share an origin"
                onChange={(e) => setBasis(e.target.value)}
              />
            </label>
            <div className="an-actions">
              <Button size="small" type="primary" disabled={!label.trim()} loading={create.isPending} onClick={() => create.mutate()}>
                Create group
              </Button>
              <Button size="small" onClick={() => setOpen(false)}>
                Cancel
              </Button>
            </div>
          </div>
        ) : (
          <div className="an-actions">
            <Button size="small" onClick={() => setOpen(true)}>
              Record a review…
            </Button>
          </div>
        ))}
    </div>
  );
}
