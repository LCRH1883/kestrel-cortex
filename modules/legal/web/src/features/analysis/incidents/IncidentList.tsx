import { PlusOutlined } from "@ant-design/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, Button, Input, Select } from "antd";
import { useState, type ReactNode } from "react";
import { ListRow, PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { TextAction } from "../../claims/ui";
import { useIncidentMenu } from "./incidentMenus";
import { incidentApi, writeError, type IncidentDetail, type IncidentSummary } from "./api";

interface Props {
  code: string;
  incidents: IncidentSummary[] | undefined;
  loading: boolean;
  error?: string;
  selected?: string;
  onSelect: (localId: string) => void;
  onCreated: (inc: IncidentDetail) => void;
}

/** Left panel: the proceeding's incidents (children under their parent) and the "New incident" form. */
export function IncidentList({ code, incidents, loading, error, selected, onSelect, onCreated }: Props) {
  const [adding, setAdding] = useState(false);
  const { bind, menu } = useContextMenuAt();
  const rowMenu = useIncidentMenu(code, onSelect);
  const all = incidents ?? [];
  const ids = new Set(all.map((i) => i.local_id));
  const childrenOf = (localId: string | null) =>
    all.filter((i) => (localId === null ? !i.parent || !ids.has(i.parent.local_id) : i.parent?.local_id === localId));

  function rows(parent: string | null, depth: number, seen: Set<string>): ReactNode[] {
    return childrenOf(parent).flatMap((inc) => {
      if (seen.has(inc.local_id)) return [];
      const next = new Set(seen).add(inc.local_id);
      return [
        <ListRow
          key={inc.local_id}
          className="inc-list-row"
          style={{ paddingLeft: 12 + depth * 16 }}
          selected={inc.local_id === selected}
          onClick={() => onSelect(inc.local_id)}
          {...bind(() => rowMenu(inc))}
          title={
            <>
              {depth > 0 && <span className="muted" aria-hidden>↳ </span>}
              <span className="id">{inc.local_id}</span> {inc.label}
            </>
          }
          secondary={
            <span className="cl-meta">
              {inc.member_count} {inc.member_count === 1 ? "event" : "events"}
              {inc.span?.date_label ? ` · ${inc.span.date_label}` : ""}
              {depth > 0 && inc.parent ? ` · part of ${inc.parent.local_id}` : ""}
            </span>
          }
        />,
        ...rows(inc.local_id, depth + 1, next),
      ];
    });
  }

  return (
    <div className="inc-left">
      {menu}
      <PanelSection
        title="Incidents"
        count={all.length}
        extra={
          <TextAction icon={<PlusOutlined aria-hidden />} onClick={() => setAdding((a) => !a)} aria-expanded={adding}>
            New incident
          </TextAction>
        }
      >
        {adding && (
          <NewIncidentForm
            code={code}
            incidents={all}
            onCancel={() => setAdding(false)}
            onCreated={(inc) => {
              setAdding(false);
              onCreated(inc);
            }}
          />
        )}
        {error && <Alert type="error" showIcon banner title={error} />}
        {loading && <p className="an-pad an-note">Loading…</p>}
        {!loading && all.length === 0 && (
          <p className="an-pad an-note">
            No incidents yet. An incident groups events for review; it is not an assumed wrong.
          </p>
        )}
        <div className="inc-list">
          {rows(null, 0, new Set())}
        </div>
      </PanelSection>
    </div>
  );
}

function NewIncidentForm({
  code,
  incidents,
  onCancel,
  onCreated,
}: {
  code: string;
  incidents: IncidentSummary[];
  onCancel: () => void;
  onCreated: (inc: IncidentDetail) => void;
}) {
  const [label, setLabel] = useState("");
  const [summary, setSummary] = useState("");
  const [parent, setParent] = useState<string | undefined>();
  const create = useMutation({
    mutationFn: () => incidentApi.create(code, { label: label.trim(), summary: summary.trim(), parent: parent ?? null }),
    onSuccess: onCreated,
  });
  return (
    <form
      className="an-form inc-form"
      aria-label="New incident"
      onSubmit={(e) => {
        e.preventDefault();
        if (label.trim()) create.mutate();
      }}
    >
      <PropertyList labelWidth={72}>
        <Prop label="Name">
          <Input size="small" aria-label="Incident name" value={label} maxLength={300} onChange={(e) => setLabel(e.target.value)} autoFocus />
        </Prop>
        <Prop label="Summary">
          <Input.TextArea
            size="small"
            aria-label="Neutral summary"
            placeholder="What the events are, in neutral words"
            autoSize={{ minRows: 2, maxRows: 6 }}
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
          />
        </Prop>
        <Prop label="Part of">
          <Select
            size="small"
            allowClear
            aria-label="Parent incident"
            placeholder="None"
            style={{ width: "100%" }}
            value={parent}
            onChange={(v?: string) => setParent(v)}
            options={incidents.map((i) => ({ value: i.local_id, label: `${i.local_id} · ${i.label}` }))}
          />
        </Prop>
      </PropertyList>
      <p className="an-note">An incident is a grouping of events for review, not an assumed criminal or civil wrong.</p>
      {create.isError && <Alert type="error" showIcon title={writeError(create.error)} />}
      <div className="inc-form-buttons">
        <Button size="small" onClick={onCancel}>
          Cancel
        </Button>
        <Button size="small" type="primary" htmlType="submit" loading={create.isPending} disabled={!label.trim()}>
          Create incident
        </Button>
      </div>
    </form>
  );
}
