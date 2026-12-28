import { PlusOutlined, TeamOutlined } from "@caseorg/ui/icons";
import { ItemTable, NameMark, type ItemColumn } from "@caseorg/core-web/features/things/ItemTable";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Skeleton } from "antd";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { groupsApi, groupsQueryKey, type PartyGroupRow } from "@caseorg/ui/parties/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { RoleChip } from "../../people/RoleChip";
import { useGroupPanel } from "../groups/GroupDetail";
import { groupNotes, treeOrder } from "../groups/groupRows";
import { NewGroupModal } from "../groups/NewGroupModal";
import { caseRolesApi } from "../people/api";
import { refreshCase } from "../refresh";
import { AddPartyModal, type FixedParty } from "./AddPartyModal";
import { partiesApi, ROLE_OPTIONS, STATUS_LABEL, type CaseParty } from "./api";
import { PartyStatusChip, usePartyPanel } from "./PartyDetail";
import { usePeopleCsv } from "./PeopleCsv";

const SIDE_LABEL: Record<string, string> = { ours: "Our side", opposing: "Opposing", neutral: "Neutral" };
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const roleRank = (role: string) => {
  const at = ROLE_OPTIONS.findIndex((r) => r.value === role);
  return at < 0 ? ROLE_OPTIONS.length : at;
};

/**
 * People & things → Parties & groups, on one page: the parties in title order, everyone in a role, and the groups you
 * made. /case/parties and /case/groups both open it (?party=, ?group=); the second starts at the groups.
 */
export function PartiesPage({ code, atGroups }: { code: string; atGroups: boolean }) {
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const partyId = Number(params.get("party")) || undefined;
  const groupId = Number(params.get("group")) || undefined;
  const parties = useQuery({ queryKey: ["case-parties", code], queryFn: () => partiesApi.list(code) });
  const groups = useQuery({ queryKey: groupsQueryKey(code), queryFn: () => groupsApi.list(code) });
  const lawyers = useQuery({ queryKey: ["case-roles", code, "lawyer"], queryFn: () => caseRolesApi.list(code, { role: "lawyer" }) });
  // Role groups follow the parties, so reload groups whenever the party list reloads.
  const refetchGroups = groups.refetch;
  useEffect(() => {
    if (parties.dataUpdatedAt) void refetchGroups();
  }, [parties.dataUpdatedAt, refetchGroups]);

  const [adding, setAdding] = useState<{ role?: string; fixed?: FixedParty } | null>(null);
  const [newGroup, setNewGroup] = useState(false);
  const csv = usePeopleCsv(code);
  const all = parties.data ?? [];
  const groupRows = groups.data ?? [];
  const party = all.find((x) => x.id === partyId);
  const group = party ? undefined : groupRows.find((g) => g.id === groupId);
  const open = (key: "party" | "group", id?: number) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      next.delete("party");
      next.delete("group");
      if (id) next.set(key, String(id));
      return next;
    });

  const groupsAt = useRef<HTMLDivElement>(null);
  const ready = parties.isSuccess && groups.isSuccess;
  useEffect(() => {
    if (atGroups && ready) groupsAt.current?.scrollIntoView({ block: "start" });
  }, [atGroups, ready]);

  const partyPanel = usePartyPanel({
    code, party, parties: all, onSelect: (id) => open("party", id), onGone: () => open("party"),
    onAddPerson: (fixed) => setAdding({ fixed }),
    onAddRole: (p) => setAdding({ fixed: { party_id: p.party_id, name: p.name, kind: p.kind } }),
  });
  const groupPanel = useGroupPanel({ code, group, groups: groupRows, parties: all, onGone: () => open("group") });

  const ordered = [...all].sort((a, b) =>
    Number(a.status === "removed") - Number(b.status === "removed") || roleRank(a.role) - roleRank(b.role) || a.order - b.order);
  const tools = useListTools(ordered, {
    Name: (x) => x.name, Kind: (x) => x.kind, Side: (x) => SIDE_LABEL[x.side], Status: (x) => STATUS_LABEL[x.status],
  }, "parties");
  const actsFor = (p: CaseParty) => (lawyers.data ?? []).filter((r) => r.is_current && r.acts_for.some((a) => a.id === p.id));
  const partyColumns: ItemColumn<CaseParty>[] = [
    { key: "role", title: "Role", width: 150, render: (p) => <RoleChip role="party" label={p.role_label} side={p.side} /> },
    { key: "side", title: "Side", width: 100, from: 860, render: (p) => SIDE_LABEL[p.side] },
    {
      key: "lawyer", title: "Who acts for them", width: 190, from: 600, render: (p) => {
        const mine = actsFor(p);
        if (!mine.length) return <span className="muted">Nobody recorded</span>;
        return mine.map((r, i) => <span key={r.id}>{i > 0 && ", "}<RefLink to={`/c/${encodeURIComponent(code)}/case/lawyers?entry=${r.id}`}>{r.person.name}</RefLink></span>);
      },
    },
    { key: "status", title: "Status", width: 140, from: 480, render: (p) => <PartyStatusChip party={p} /> },
  ];
  const byId = new Map(groupRows.map((g) => [g.id, g]));
  const groupColumns: ItemColumn<PartyGroupRow>[] = [
    {
      key: "members", title: "Members", render: (g) => {
        const names = all.filter((p) => g.member_ids.includes(p.id));
        return (
          <span className="it-chips" title={names.map((p) => p.name).join(", ")}>
            {names.slice(0, 3).map((p) => <span key={p.id} className={`chip ${p.side === "opposing" ? "chip--thing" : "chip--person"}`}>{p.short_name || p.name}</span>)}
            {names.length > 3 && <span className="muted">+{names.length - 3}</span>}
          </span>
        );
      },
    },
    { key: "used", title: "Chosen", width: 110, from: 600, render: (g) => (g.used_by ? plural(g.used_by, "time") : <span className="muted">Not yet</span>) },
    { key: "count", title: "Count", width: 90, from: 480, render: (g) => <span className="num">{g.member_ids.length}</span> },
  ];
  const groupTable = (label: string, rows: PartyGroupRow[]) => (
    <ItemTable label={label} nameTitle="Group" rows={rows} rowKey={(g) => String(g.id)} selected={group ? String(group.id) : null}
      name={(g) => g.name} sub={(g) => groupNotes(g, (id) => byId.get(id)?.name)} columns={groupColumns} onOpen={(g) => open("group", g.id)} />
  );
  const roleGroups = groupRows.filter((g) => g.kind === "role");
  const custom = treeOrder(groupRows.filter((g) => g.kind === "custom"));
  const none = parties.isSuccess && !all.length;
  const addParty = <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setAdding({})}>Add party</Button>;

  return (
    <Workspace id="case-parties" limits={{ right: { def: 348, min: 300, max: 560 } }} reveal={{ right: party?.id ?? group?.id }}
      right={partyPanel ?? groupPanel ?? {
        title: "Details", label: "Party details", content: <p className="panel-hint">Choose a party or a group to see and change its details.</p>,
      }}>
      <PageHeader title="Parties & groups" sub={ready && `${plural(all.length, "party", "parties")} · ${plural(groupRows.length, "group")}`}
        actions={<>
          <Button onClick={() => setNewGroup(true)}>New group</Button>
          {!none && addParty}
          <MoreMenu label="More for parties" items={[
            ...ROLE_OPTIONS.map((r) => ({ key: r.value, label: `Add ${r.label.toLowerCase()}`, icon: <PlusOutlined />, onSelect: () => setAdding({ role: r.value }) })),
            { type: "divider" }, ...csv.items,
          ]} />
        </>} />
      <div className="it-scroll case-page">
        {!ready ? <div className="panel-pad"><Skeleton active /></div> : none ? (
          <EmptyState icon={<TeamOutlined />} title="No parties yet" actions={<>
            <Button type="primary" onClick={() => setAdding({ role: "plaintiff" })}>Add a plaintiff</Button>
            <Button onClick={() => setAdding({ role: "defendant" })}>Add a defendant</Button>
          </>}>
            Add who is bringing the claim and who it is against. Groups for each role appear here once there are parties.
          </EmptyState>
        ) : (
          <>
            <div className="sect-head">
              <h2>Parties</h2><span className="muted num">{all.length}</span>
              <p>In the order they appear in the case title</p>
              <span className="case-push">{tools.controls}</span>
            </div>
            <ItemTable label="Parties" nameTitle="Name" rows={tools.rows} rowKey={(p) => String(p.id)} selected={party ? String(party.id) : null}
              icon={(p) => <NameMark name={p.name} square={p.kind === "organization"} />} name={(p) => p.name}
              sub={(p) => [p.kind === "organization" ? "Organization" : "Person", p.representative].filter(Boolean).join(" · ")}
              rowClass={(p) => (p.status === "removed" ? "is-removed" : "")} columns={partyColumns} onOpen={(p) => open("party", p.id)} />
          </>
        )}
        {ready && !none && (
          <div ref={groupsAt}>
            {roleGroups.length > 0 && <>
              <div className="sect-head">
                <h2>Everyone in a role</h2><span className="muted num">{roleGroups.length}</span><p>Kept up to date from the parties’ roles</p>
              </div>
              {groupTable("Everyone in a role", roleGroups)}
            </>}
          </div>
        )}
        {ready && (!none || custom.length > 0) && (
          <>
            <div className="sect-head">
              <h2>Groups you made</h2><span className="muted num">{custom.length}</span>
              <p>{custom.length ? "Choose a group on a claim, and anyone who joins later is included" : "None yet"}</p>
            </div>
            {custom.length > 0 && groupTable("Groups you made", custom)}
          </>
        )}
      </div>
      {csv.dialog}
      <NewGroupModal code={code} groups={groupRows} parties={all} open={newGroup} onClose={() => setNewGroup(false)}
        onAdded={(id) => { void groups.refetch(); open("group", id); }} />
      <AddPartyModal code={code} open={adding !== null} fixed={adding?.fixed} defaultRole={adding?.role} onClose={() => setAdding(null)}
        onAdded={(id) => { void refreshCase(queryClient, code, "parties"); open("party", id); }} />
    </Workspace>
  );
}
