import { keepOpenRow } from "@caseorg/core-web/features/keepOpenRow";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { PlusOutlined } from "@caseorg/ui/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, Button, Input, Select } from "antd";
import { useState, type ReactNode } from "react";
import type { SidePanel } from "@caseorg/ui/shell/Workspace";
import { ListRow, PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { CompareCases } from "../AnalysisLayout";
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

/** Left panel: the case's incidents (parts under their parent), the "New incident" form and the compared cases. */
export function useIncidentPanel({ code, incidents, loading, error, selected, onSelect, onCreated }: Props): SidePanel {
  const [adding, setAdding] = useState(false);
  const { bind, menu } = useContextMenuAt();
  const rowMenu = useIncidentMenu(code, onSelect);
  const tools = useListTools(incidents ?? [], {
    Number: i => i.local_id, Name: i => i.label, Summary: i => i.summary,
  }, "incidents");
  const all = keepOpenRow(incidents ?? [], tools.rows, i => i.local_id === selected);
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
          data-depth={Math.min(depth, 3)}
          selected={inc.local_id === selected}
          onClick={() => onSelect(inc.local_id)}
          {...bind(() => rowMenu(inc))}
          title={
            <>
              <span className="inc-list-top">
                <span className="id">{depth > 0 && <span aria-hidden>↳ </span>}{inc.local_id}</span>
                <span>{inc.member_count} {inc.member_count === 1 ? "event" : "events"}</span>
              </span>
              <span className="inc-list-name">{inc.label}</span>
            </>
          }
          secondary={
            [inc.span?.date_label && dateText(inc.span.date_label), depth > 0 && inc.parent && `part of ${inc.parent.local_id}`]
              .filter(Boolean).join(" · ") || "No dated core event"
          }
        />,
        ...rows(inc.local_id, depth + 1, next),
      ];
    });
  }

  return {
    label: "Incidents",
    title: "All incidents",
    extra: <>
      <Button type="text" size="small" icon={<PlusOutlined aria-hidden />} onClick={() => setAdding((a) => !a)} aria-expanded={adding}
        aria-label="New incident">
        New
      </Button>
      {tools.controls}
    </>,
    content: (
      <div className="inc-left">
        {menu}
        {adding && (
          <NewIncidentForm
            code={code}
            incidents={incidents ?? []}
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
            {tools.active ? "No matching incidents." : "No incidents yet. An incident groups events for review."}
          </p>
        )}
        {all !== tools.rows && (
          <div role="status" className="an-pad">
            Open incident shown outside filters.
            <Button size="small" type="link" onClick={tools.clearFilters}>Clear filters</Button>
          </div>
        )}
        <div className="inc-list">
          {rows(null, 0, new Set())}
        </div>
        <PanelSection title="Compare with cases" defaultOpen={false}>
          <CompareCases />
        </PanelSection>
      </div>
    ),
  };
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
          <Input aria-label="Incident name" value={label} maxLength={300} onChange={(e) => setLabel(e.target.value)} autoFocus />
        </Prop>
        <Prop label="Summary">
          <Input.TextArea
            aria-label="Neutral summary"
            placeholder="What the events are, in neutral words"
            autoSize={{ minRows: 2, maxRows: 6 }}
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
          />
        </Prop>
        <Prop label="Part of">
          <Select
            allowClear
            aria-label="Parent incident"
            placeholder="None"
            value={parent}
            onChange={(v?: string) => setParent(v)}
            options={incidents.map((i) => ({ value: i.local_id, label: `${i.local_id} · ${i.label}` }))}
          />
        </Prop>
      </PropertyList>
      <p className="an-note">An incident is a grouping of events for review, not an assumed criminal or civil wrong.</p>
      {create.isError && <Alert type="error" showIcon title={writeError(create.error)} />}
      <div className="inc-form-buttons">
        <Button onClick={onCancel}>
          Cancel
        </Button>
        <Button type="primary" htmlType="submit" loading={create.isPending} disabled={!label.trim()}>
          Create incident
        </Button>
      </div>
    </form>
  );
}
