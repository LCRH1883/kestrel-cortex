import { DisplayIcon, PlusOutlined, TeamOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Skeleton } from "antd";
import { useEffect, useState } from "react";
import { ItemTable, NameMark, type ItemColumn } from "@caseorg/core-web/features/things/ItemTable";
import { keepOpenRow } from "@caseorg/core-web/features/keepOpenRow";
import { FilterBar, type FacetField } from "@caseorg/ui/lists/FilterBar";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { EmptyState } from "@caseorg/ui/shell/parts";
import type { PeopleAcross, PeopleFilter, PersonAcross } from "./api";
import { CountCell, CountsFailed, LastMentioned, Num } from "./Counts";
import { inPeopleTab, type PeopleTab } from "./peopleTabWords";
import { RoleChips } from "./PersonProfile";
import { usePeopleSummary, type PersonSummary } from "./summaryApi";
import { messagesSent, messageWords } from "./summaryWords";
import { caseRoleSummary, plural, roleNotes } from "./words";

const KINDS = [
  { value: "person", label: "People" },
  { value: "organization", label: "Organizations" },
];

interface Props {
  caseCode?: string;
  tab: PeopleTab;
  data: PeopleAcross | undefined;
  /** The roles, sides and cases there are to choose from (from the unfiltered list). */
  options: PeopleAcross | undefined;
  loading: boolean;
  error: boolean;
  filter: PeopleFilter;
  selectedId?: number;
  onFilter: (change: Partial<PeopleFilter> & { tab?: string }) => void;
  onSelect: (id: number) => void;
  onAdd: () => void;
  intro: string;
}

/** The people of the open tab: one filter bar and the list. The open person stays listed whatever the filters are. */
export function PeopleTable({ caseCode, tab, data, options, loading, error, filter, selectedId, onFilter, onSelect, onAdd, intro }: Props) {
  // Search waits for a pause in typing before asking the server.
  const [q, setQ] = useState(filter.q);
  useEffect(() => setQ(filter.q), [filter.q]);
  useEffect(() => {
    if (q.trim() === filter.q) return;
    const t = setTimeout(() => onFilter({ q: q.trim() }), 250);
    return () => clearTimeout(t);
  }, [q]); // eslint-disable-line react-hooks/exhaustive-deps

  const scope = caseCode || filter.case || undefined;
  const rolesOf = (p: PersonAcross) => (scope ? p.roles.filter((r) => r.case.code === scope) : p.roles);
  const inTab = (data?.people ?? []).filter((p) => inPeopleTab(p, tab, scope));
  // The list never waits for the counts; until they are read a cell says so and sorts last.
  const counts = usePeopleSummary(caseCode);
  const state = { loading: counts.isPending, people: counts.data };
  const of = (p: PersonAcross) => counts.data?.[p.party_id];
  const [showKind, setShowKind] = useListSetting("people:kind", false);
  const tools = useListTools(inTab, {
    Name: (p) => p.name, Kind: (p) => p.kind,
    ...(caseCode && {
      Files: (p: PersonAcross) => of(p)?.files,
      Messages: (p: PersonAcross) => { const s = of(p); return s && messagesSent(s); },
      Events: (p: PersonAcross) => of(p)?.events,
      Claims: (p: PersonAcross) => of(p)?.claims.length,
      "Last mentioned": (p: PersonAcross) => of(p)?.last?.date,
    }),
  }, "people");
  const people = keepOpenRow(options?.people ?? [], tools.rows, (p) => p.party_id === selectedId);
  const filtered = Boolean(filter.q || filter.role || filter.side || filter.kind || tools.active || tab !== "everyone");
  const fields: FacetField[] = [
    ...(caseCode ? [] : [{ key: "case", label: "Case", multiple: false,
      options: (options?.cases ?? []).map((c) => ({ value: c.code, label: c.label })) }]),
    { key: "role", label: "Role", multiple: false, options: options?.roles ?? [] },
    { key: "side", label: "Side", multiple: false, options: options?.sides ?? [] },
    { key: "kind", label: "Kind", multiple: false, options: KINDS },
  ];
  const one = (v: string) => (v ? [v] : []);
  const value = { case: one(caseCode ? "" : filter.case), role: one(filter.role), side: one(filter.side), kind: one(filter.kind) };

  const number = (key: string, width: number, from: ItemColumn<PersonAcross>["from"], n: (s: PersonSummary) => number,
    words: (s: PersonSummary) => string): ItemColumn<PersonAcross> => ({
    key, width, from, title: <span className="pn">{tools.heading(key)}</span>,
    render: (p) => <CountCell state={state} id={p.party_id} number draw={(s) => <Num n={n(s)} title={words(s)} />} />,
  });
  const columns: ItemColumn<PersonAcross>[] = [
    ...(caseCode && !showKind ? [] : [{ key: "kind", title: tools.heading("Kind"), width: 120, from: 600 as const,
      render: (p: PersonAcross) => (p.kind === "organization" ? "Organization" : "Person") }]),
    {
      key: "roles", title: caseCode ? "Role in this case" : "Roles", width: caseCode ? 110 : undefined,
      render: (p) => <span title={caseRoleSummary(p.roles, scope)}><RoleChips roles={rolesOf(p)} /></span>,
    },
    ...(caseCode ? [] : [{
      key: "cases", title: "Cases", from: 720 as const,
      render: (p: PersonAcross) => [...new Set(p.roles.map((r) => r.case.label))].join(", "),
    }]),
    // Files, Messages and Events step aside first when the list is narrow; Claims and Last mentioned stay.
    ...(caseCode ? [
      number("Files", 48, 720, (s) => s.files, (s) => plural(s.files, "file")),
      number("Messages", 80, 720, messagesSent, (s) => `${messageWords(s)}${s.received ? `; received ${s.received.toLocaleString("en-CA")}` : ""}`),
      number("Events", 58, 720, (s) => s.events, (s) => plural(s.events, "event")),
      number("Claims", 58, undefined, (s) => s.claims.length,
        (s) => s.claims.map((c) => `${c.local_id} ${c.title}`).join("\n") || "No claims"),
      { key: "last", title: tools.heading("Last mentioned"), width: 104,
        render: (p: PersonAcross) => <CountCell state={state} id={p.party_id} draw={(s) => <LastMentioned last={s.last} />} /> },
    ] : []),
  ];

  return (
    <>
      <FilterBar label="People filters"
        search={{ value: q, onChange: setQ, label: "Search people", placeholder: "Name, number, email or alias" }}
        fields={fields} value={value} onChange={(next, key) => onFilter({ [key]: next[key]?.[0] ?? "" })}
        onClearAll={() => {
          setQ("");
          tools.clearFilters();
          onFilter({ q: "", ...(caseCode ? {} : { case: "" }), role: "", side: "", kind: "" });
        }}
        trailing={<>
          <span className="muted num" role="status">{loading ? "Loading…" : `${tools.rows.length} of ${inTab.length}`}</span>
          {caseCode && counts.isPending && <span className="sr-only" role="status">Counting files and messages…</span>}
          {tools.controls}
          {caseCode && (
            <MoreMenu label="Display" selectedKeys={showKind ? ["kind"] : []}
              items={[{ key: "kind", label: "Show the Kind column", onSelect: () => setShowKind(!showKind) }]}>
              <DisplayIcon aria-hidden /> Display
            </MoreMenu>
          )}
        </>} />
      {counts.isError && !error && (
        <CountsFailed words="Could not count files and messages." retry={() => void counts.refetch()} busy={counts.isFetching} />
      )}
      {error ? <div className="panel-pad"><Alert type="error" showIcon title="Could not load the people." /></div> : (
        <div className="it-scroll">
          {loading ? <div className="panel-pad"><Skeleton active title={false} paragraph={{ rows: 6 }} /></div> : people.length > 0 ? (
            <ItemTable label="People" nameTitle={tools.heading("Name")} rows={people} rowKey={(p) => String(p.party_id)}
              selected={selectedId ? String(selectedId) : null} onOpen={(p) => onSelect(p.party_id)}
              icon={(p) => <NameMark name={p.name} square={p.kind === "organization"} />} name={(p) => p.name}
              sub={(p) => roleNotes(rolesOf(p))} columns={columns} />
          ) : filtered ? (
            <EmptyState title="Nobody matches">Merged records are found under the record that was kept.</EmptyState>
          ) : (
            <EmptyState icon={<TeamOutlined />} title="Nobody here yet"
              actions={<Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={onAdd}>Add person or organization</Button>}>
              {intro}
            </EmptyState>
          )}
        </div>
      )}
    </>
  );
}
