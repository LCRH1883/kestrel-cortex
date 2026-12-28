import { FileTextOutlined } from "@caseorg/ui/icons";
import { ItemTable, type ItemColumn } from "@caseorg/core-web/features/things/ItemTable";
import { Skeleton } from "antd";
import { useState, type ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { EmptyState, Toolbar } from "@caseorg/ui/shell/parts";
import { sideSummary } from "../parties/sides";
import { amountText, type ReliefItem } from "./api";
import { ReliefStatus } from "./ReliefDetail";

type Scope = "all" | "general" | "linked";

/** What is being asked for (relief sought): every remedy, in pleading order. */
export function ReliefTable({ code, items, loading, selectedId, onSelect, add }: {
  code: string;
  items: ReliefItem[] | undefined;
  loading: boolean;
  selectedId?: string;
  onSelect: (id: string) => void;
  /** The Add relief button, for the empty list. */
  add: ReactNode;
}) {
  const [scope, setScope] = useState<Scope>("all");
  const all = items ?? [];
  const list = all.filter((r) => (scope === "all" ? true : scope === "general" ? r.claims.length === 0 : r.claims.length > 0));
  const columns: ItemColumn<ReliefItem>[] = [
    {
      key: "by", title: "Asked by", width: 160, from: 720,
      render: (r) => { const by = sideSummary(r.sides.sought_by); return by ? <span className="chip chip--person">{by}</span> : <span className="muted">Nobody chosen</span>; },
    },
    {
      key: "claims", title: "Claims", width: 130, from: 480,
      render: (r) => (r.claims.length ? (
        <span className="it-chips">{r.claims.map((c) => <RefLink key={c.local_id} to={claimUrl(code, c.local_id)} title={c.title}>{c.local_id}</RefLink>)}</span>
      ) : <span className="muted">General</span>),
    },
    { key: "status", title: "Status", width: 150, from: 480, render: (r) => <ReliefStatus item={r} /> },
  ];
  if (loading) return <div className="panel-pad"><Skeleton active /></div>;
  if (!all.length) {
    return (
      <EmptyState icon={<FileTextOutlined />} title="No relief recorded yet" actions={add}>
        List each thing the court is asked to order, and the claims it rests on.
      </EmptyState>
    );
  }
  return (
    <>
      <Toolbar>
        <PickMenu<Scope> label="Show" value={scope} onChange={setScope} options={[
          { value: "all", label: "All" }, { value: "general", label: "General" }, { value: "linked", label: "Linked to a claim" },
        ]} />
        <span className="muted case-push" role="status">{list.length} {list.length === 1 ? "item" : "items"}, in pleading order</span>
      </Toolbar>
      <div className="it-scroll">
        <ItemTable label="What is being asked for" nameTitle="What is asked for" rows={list} rowKey={(r) => r.local_id} selected={selectedId ?? null}
          icon={(r) => <span className="id case-relief-id">{r.local_id}</span>} name={(r) => <span title={r.wording}>{r.wording || r.kind_label}</span>}
          sub={(r) => [r.wording && r.kind !== "other" ? r.kind_label : "", amountText(r)].filter(Boolean).join(" · ")}
          columns={columns} onOpen={(r) => onSelect(r.local_id)} />
        <p className="case-foot">“General” means the item does not rest on one claim, such as costs or interest.</p>
      </div>
    </>
  );
}
