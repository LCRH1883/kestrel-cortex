import { useQuery } from "@tanstack/react-query";
import { Table } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { applicationsUrl } from "@caseorg/ui/links/urls";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { listOrderRequirements } from "../applications/api";
import type { Requirement } from "../applications/requirementTypes";
import { requirementPath, stateOf, titleOf } from "../applications/requirementWords";

/** The dates the case's orders set that are still to be met. They are entered and changed on Applications. */
export function OrderDates({ code, onLeave }: { code: string; onLeave: () => void }) {
  const query = useQuery({ queryKey: ["order-requirements", code], queryFn: () => listOrderRequirements(code) });
  if (query.isError) return <p className="cal-quiet" role="alert">The dates from orders could not be loaded.</p>;
  const rows = query.data?.requirements.filter((r) => r.state === "open" && r.due_date) ?? [];
  if (!query.data || !rows.length) return null;
  const { today } = query.data;
  return (
    <section aria-labelledby="cal-order-dates">
      <h3 id="cal-order-dates" className="cal-heading">From the orders</h3>
      <Table<Requirement> rowKey="id" pagination={{ pageSize: 8, hideOnSinglePage: true }} dataSource={rows} columns={[
        { title: "Due", key: "due", width: 170, render: (_, r) => <span className="num">{formatDate(r.due_date)}</span> },
        { title: "Who", key: "who", width: 170, render: (_, r) => r.bound?.name ?? <span className="muted">Not chosen</span> },
        { title: "What the order requires", key: "what",
          render: (_, r) => <RefLink to={requirementPath((id) => applicationsUrl(code, id), r)} onClick={(e) => { if (!e.metaKey && !e.ctrlKey) onLeave(); }}>{titleOf(r)}</RefLink> },
        { title: "Status", key: "state", width: 180, render: (_, r) => {
          const state = stateOf(r, today);
          return <StatusChip tone={state.tone}>{state.text}</StatusChip>;
        } },
      ]} />
    </section>
  );
}
