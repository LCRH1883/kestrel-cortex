import { AiIcon, PlusOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Skeleton, Table } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useState, type ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { documentsUrl } from "@caseorg/ui/links/urls";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { rowKeys } from "../register/courtList";
import type { OrderRequirements as Data, Requirement } from "./requirementTypes";
import { dateOf, groupsOf, pastWords, placeOf, stateOf, titleOf } from "./requirementWords";

/** What the orders require: under the applications, each thing an order of this case tells someone to do. */
export function OrderRequirements({ code, data, error, onRetry, selectedId, onSelect, onAdd, onFind, reading, suggestions, menuFor, filtered, wide }: {
  code: string;
  data: Data | undefined;
  error: Error | null;
  onRetry: () => void;
  selectedId: number | null;
  onSelect: (r: Requirement) => void;
  onAdd: () => void;
  /** Ask AI to look in an order. Shown only while the server allows it; what already waits is shown either way. */
  onFind: () => void;
  /** AI is reading an order now. */
  reading: boolean;
  /** What AI found, under the list and never counted in it. */
  suggestions: ReactNode;
  menuFor: (r: Requirement) => ContextMenuItem[];
  /** The applications above are filtered; this list never is. */
  filtered: boolean;
  /** Room for the Who and Date columns; otherwise the name joins the second line and the date goes under the state. */
  wide: boolean;
}) {
  const rowMenu = useContextMenuAt();
  const [showPast, setShowPast] = useState(false);
  const [showUnassigned, setShowUnassigned] = useState(false);

  if (error)
    return <Alert className="court-pad" type="error" showIcon title="The order requirements could not be loaded"
      action={<Button size="small" onClick={onRetry}>Try again</Button>} />;
  if (!data) return <Skeleton active title={false} paragraph={{ rows: 3 }} className="court-pad" />;

  const { today, counts } = data;
  const byId = new Map(data.requirements.map((r) => [r.id, r]));
  const groups = groupsOf(data.requirements);
  const pastOpen = showPast || groups.past.some((r) => r.id === selectedId);
  const unassignedOpen = showUnassigned || data.unassigned.some((r) => r.id === selectedId);

  const columns: ColumnsType<Requirement> = [
    {
      title: "Requirement", key: "what",
      render: (_, r) => (
        <div className="cell2">
          <span className="cell2-main req-title" title={titleOf(r)}>{titleOf(r)}</span>
          <span className="cell2-sub">
            {r.order ? <RefLink to={documentsUrl(code, r.order.family_id)}>{r.order.label}</RefLink> : <span>{r.application?.title ?? r.order_name}</span>}
            {placeOf(r) && <span>{placeOf(r)}</span>}
            {r.place.missing && <span>{r.source_quality === "entered_order" ? "No page and paragraph yet" : "Waiting for the written order"}</span>}
            {!wide && r.bound && <span>{r.bound.name}</span>}
          </span>
          {r.place.warning && <span className="cell2-sub cell2-warn">{r.place.warning}</span>}
        </div>
      ),
    },
    ...(wide ? [{
      title: "Who", key: "who", width: 110,
      render: (_: unknown, r: Requirement) => r.bound?.name ?? <span className="muted">Not chosen</span>,
    }] : []),
    ...(wide ? [{
      title: "Date", key: "date", width: 158,
      render: (_: unknown, r: Requirement) => {
        const [main, note] = dateOf(r, today, r.changed_by ? byId.get(r.changed_by) : undefined);
        return (
          <div className="cell2">
            <span className="cell2-plain num">{main}</span>
            {note && <span className="cell2-sub">{note}</span>}
          </div>
        );
      },
    }] : []),
    {
      title: "State", key: "state", width: 186,
      render: (_, r) => {
        const state = stateOf(r, today);
        return (
          <div className="req-state">
            <StatusChip tone={state.tone}>{state.text}</StatusChip>
            {!wide && <span className="cell2-sub num">{dateOf(r, today)[0]}</span>}
            {state.note && <span className="cell2-sub">{state.note}</span>}
          </div>
        );
      },
    },
  ];
  const table = (label: string, rows: Requirement[]) => (
    <Table<Requirement> size="small" pagination={false} rowKey="id" columns={columns} dataSource={rows} tableLayout="fixed"
      showHeader={false} aria-label={label}
      rowClassName={(r) => (r.id === selectedId ? "is-selected" : "")}
      onRow={(r) => {
        const menu = rowMenu.bind(() => menuFor(r));
        return { ...menu, ...rowKeys(() => onSelect(r), menu.onKeyDown), onClick: () => onSelect(r), "aria-selected": r.id === selectedId };
      }} />
  );
  const group = (label: string, rows: Requirement[], note?: string) => rows.length > 0 && (
    <>
      <h3 className="court-list-group req-group">{label}{note && <span>{note}</span>}</h3>
      {table(label, rows)}
    </>
  );

  return (
    <section aria-labelledby="order-requirements">
      <div className="req-head">
        <h2 id="order-requirements">What the orders require</h2>
        <span className="muted num">{counts.open + counts.on_hold}</span>
        {counts.overdue > 0 && <StatusChip tone="bad">{counts.overdue} overdue</StatusChip>}
        {data.find_with && <Button size="small" type="text" icon={<AiIcon aria-hidden />} onClick={onFind}>Find in the order</Button>}
        <Button size="small" type="text" icon={<PlusOutlined aria-hidden />} aria-label="Add what an order requires" onClick={onAdd}>Add</Button>
        <p>Nothing is listed until a person adds it from an order.{filtered && " For all applications, whatever the filters above."}</p>
      </div>
      {data.requirements.length === 0 && <p className="court-note">Nothing recorded yet. Add what the order tells someone to do.</p>}
      {group("Our side", groups.ours)}
      {group("Other parties", groups.others)}
      {pastOpen && group("Done and changed", groups.past, "not counted above")}
      {unassignedOpen && group("No person or date named", data.unassigned)}
      {(groups.past.length > 0 || data.unassigned.length > 0) && (
        <div className="req-more">
          {groups.past.length > 0 && (
            <Button type="link" size="small" aria-expanded={pastOpen} onClick={() => setShowPast(!pastOpen)}>
              {pastOpen ? "Hide done and changed" : `Show ${pastWords(groups.past)}`}
            </Button>
          )}
          {data.unassigned.length > 0 && (
            <span>
              {data.unassigned.length === 1 ? "1 order term names no person or date." : `${data.unassigned.length} order terms name no person or date.`}
              <Button type="link" size="small" aria-expanded={unassignedOpen} aria-label={`${unassignedOpen ? "Hide" : "Show"} order terms that name no person or date`}
                onClick={() => setShowUnassigned(!unassignedOpen)}>{unassignedOpen ? "Hide" : "Show"}</Button>
            </span>
          )}
        </div>
      )}
      {reading && <p className="court-note" role="status">AI is reading an order…</p>}
      {suggestions}
      {rowMenu.menu}
    </section>
  );
}
