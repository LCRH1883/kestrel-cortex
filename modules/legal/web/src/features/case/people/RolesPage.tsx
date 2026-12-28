import { ClaimsIcon, PlusOutlined, TeamOutlined } from "@caseorg/ui/icons";
import { ItemTable, NameMark, type ItemColumn } from "@caseorg/core-web/features/things/ItemTable";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Skeleton } from "antd";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, StatusChip } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { CountCell, CountsFailed, SpeaksCell, StatementsCell, type CountState } from "../../people/Counts";
import { RoleChip } from "../../people/RoleChip";
import { usePeopleSummary } from "../../people/summaryApi";
import { partiesApi } from "../parties/api";
import { AddCaseRoleModal } from "./AddCaseRoleModal";
import { caseRolesApi, type CaseRole } from "./api";
import { useCaseRolePanel } from "./CaseRoleDetail";
import { inRoleTab, matchesRole, ROLE_TABS, type RoleTab } from "./roleTabs";

const SIDE_LABEL: Record<string, string> = { ours: "Our side", opposing: "Opposing", neutral: "Neutral" };

const LAWYER_COLUMNS: ItemColumn<CaseRole>[] = [
  {
    key: "acts", title: "Acts for", width: 260, render: (r) => (r.acts_for.length ? (
      <span className="it-chips" title={r.acts_for.map((a) => a.name).join(", ")}>
        {r.acts_for.map((a) => <span key={a.id} className="chip chip--person">{a.name}</span>)}
      </span>
    ) : <span className="muted">Nobody chosen</span>),
  },
  { key: "from", title: "From", width: 116, from: 600, render: (r) => <span className="num">{r.valid_from ? formatDate(r.valid_from) : ""}</span> },
  {
    key: "until", title: "Until", width: 134, from: 480,
    render: (r) => (r.is_current ? <StatusChip tone="ok">Acting now</StatusChip> : <span className="muted num">{r.valid_to ? formatDate(r.valid_to) : "Earlier"}</span>),
  },
];
/** Role and Side step aside when the list is narrow; what they can speak to and their statements stay. */
const peopleColumns = (code: string, state: CountState): ItemColumn<CaseRole>[] => [
  { key: "role", title: "Role", width: 112, from: 720, render: (r) => <span title={r.role_label}><RoleChip role={r.role} label={r.role_label} /></span> },
  { key: "side", title: "Side", width: 100, from: 860, render: (r) => SIDE_LABEL[r.side] ?? <span className="muted">Not known</span> },
  { key: "speaks", title: "What they can speak to",
    render: (r) => <CountCell state={state} id={r.person.party_id} draw={(s) => <SpeaksCell code={code} summary={s} />} /> },
  { key: "statements", title: "Statements", width: 170,
    render: (r) => <CountCell state={state} id={r.person.party_id} draw={(s) => <StatementsCell statements={s.statements} />} /> },
];

/** Court case → Lawyers, and People & things → Witnesses & others: one list, with the open entry (?entry=) in the details panel. */
export function RolesPage({ code, lawyers }: { code: string; lawyers: boolean }) {
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const entryId = Number(params.get("entry")) || undefined;
  const [tab, setTab] = useState<RoleTab>("all");
  const [q, setQ] = useState("");
  const [adding, setAdding] = useState(false);
  const roles = useQuery({
    queryKey: ["case-roles", code, lawyers ? "lawyers" : "people"],
    queryFn: () => caseRolesApi.list(code, lawyers ? { role: "lawyer" } : { exclude: "lawyer" }),
  });
  const parties = useQuery({ queryKey: ["case-parties", code], queryFn: () => partiesApi.list(code) });
  const list = roles.data ?? [];
  // The list never waits for the counts.
  const counts = usePeopleSummary(lawyers ? undefined : code);
  const of = (r: CaseRole) => counts.data?.[r.person.party_id];
  const inTab = list.filter((r) => inRoleTab(r, tab, of(r)?.statements.length));
  const rows = inTab.filter((r) => matchesRole(r, q, of(r)?.claims) || r.id === entryId);
  const unknown = tab === "nostatement" && !counts.data;
  const select = (id?: number) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (id) next.set("entry", String(id));
      else next.delete("entry");
      return next;
    });
  const selected = list.find((r) => r.id === entryId);
  const panel = useCaseRolePanel({ code, role: selected, lawyers, parties: parties.data ?? [], onGone: () => select() });
  const current = rows.filter((r) => r.is_current);
  const past = rows.filter((r) => !r.is_current);
  const add = <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setAdding(true)}>{lawyers ? "Add lawyer" : "Add person"}</Button>;
  const none = roles.isSuccess && !list.length;
  const heading = (words: string, n: number) => <>{words} <span className="muted num">{n}</span></>;

  return (
    <Workspace id={lawyers ? "case-lawyers" : "case-people"} limits={{ right: { def: 348, min: 300, max: 560 } }} reveal={{ right: selected?.id }}
      right={panel ?? {
        title: lawyers ? "Lawyer" : "Person", label: lawyers ? "Lawyer details" : "Person details",
        content: <p className="panel-hint">Choose someone to see and change their details.</p>,
      }}>
      <PageHeader title={lawyers ? "Lawyers" : "Witnesses & others"}
        sub={lawyers ? "Who acts for whom, now and before"
          : roles.data && `${list.length} ${list.length === 1 ? "person or organization who is not a party" : "people and organizations who are not parties"}`}
        actions={none ? undefined : add} />
      <PageTabs>
        <ViewTabs label={lawyers ? "Lawyers" : "Witnesses and others"} active={tab} onSelect={(key) => setTab(key as RoleTab)}
          tabs={ROLE_TABS[lawyers ? "lawyers" : "people"].map((t) => ({ ...t, count: roles.data && (t.key !== "nostatement" || counts.data)
            ? list.filter((r) => inRoleTab(r, t.key, of(r)?.statements.length)).length : undefined }))} />
      </PageTabs>
      {none ? (
        <EmptyState icon={lawyers ? <ClaimsIcon /> : <TeamOutlined />} title={lawyers ? "No lawyers recorded yet" : "Nobody recorded yet"} actions={add}>
          {lawyers ? "Record who acts for each party. When that changes, set the date they stopped, and the history is kept."
            : "Add witnesses, experts, custodians and people only mentioned. Parties to the claim are under Parties & groups."}
        </EmptyState>
      ) : (
        <>
          {!lawyers && (
            <FilterBar label="Witness filters" search={{ value: q, onChange: setQ, label: "Search people", placeholder: "Name, notes or claim" }}
              onClearAll={() => setQ("")} trailing={<span className="muted num" role="status">{rows.length} of {inTab.length}</span>} />
          )}
          {counts.isError && (
            <CountsFailed words="Could not load what they can speak to." retry={() => void counts.refetch()} busy={counts.isFetching} />
          )}
          <div className="it-scroll">
            {roles.isPending || (unknown && counts.isPending) ? <div className="panel-pad"><Skeleton active /></div> : (
              <ItemTable label={lawyers ? "Lawyers" : "Witnesses and others"} nameTitle={lawyers ? "Lawyer" : "Name"} rowKey={(r) => String(r.id)}
                selected={selected ? String(selected.id) : null} onOpen={(r) => select(r.id)}
                icon={(r) => <NameMark name={r.person.name} square={r.person.kind === "organization"} />} name={(r) => r.person.name}
                sub={(r) => (lawyers ? [r.title, r.firm?.name].filter(Boolean).join(" · ") : r.title)}
                columns={lawyers ? LAWYER_COLUMNS : peopleColumns(code, { loading: counts.isPending, people: counts.data })}
                groups={[
                  { key: "now", title: heading(lawyers ? "Acting now" : "Current", current.length), rows: current },
                  { key: "past", title: heading(lawyers ? "No longer acting" : "Earlier", past.length), rows: past },
                ].filter((g) => g.rows.length)} />
            )}
            {roles.isSuccess && !rows.length && !unknown && <EmptyState title="Nobody here" />}
          </div>
        </>
      )}
      <AddCaseRoleModal code={code} lawyers={lawyers} parties={parties.data ?? []} open={adding} onClose={() => setAdding(false)}
        onAdded={(id) => {
          void queryClient.invalidateQueries({ queryKey: ["case-roles", code] });
          void parties.refetch();
          select(id);
        }} />
    </Workspace>
  );
}
