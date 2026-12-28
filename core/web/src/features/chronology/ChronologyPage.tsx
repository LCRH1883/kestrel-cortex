import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { placeRows, type Place } from "@caseorg/ui/lists/ownOrder";
import { moveItems, useRowOrder } from "@caseorg/ui/lists/rowOrder";
import { PlusOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Skeleton } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type ClaimRow, type Proceeding } from "@caseorg/api-client/api";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { readPartyFilters } from "@caseorg/ui/parties/api";
import { EMPTY_PARTY_SELECTION } from "@caseorg/ui/parties/PartySelections";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import "./chronology.css";
import { BulkBar, type LastChange } from "./BulkBar";
import { ChronologyGrid } from "./ChronologyGrid";
import { countLine } from "@caseorg/ui/lists/gridColumns";
import { EventDetail } from "./EventDetail";
import { gridApi, viewsKey } from "./gridApi";
import {
  BUILT_IN, builtInOf, EMPTY_STATE, filterFields, fitLayout, legacySort, openingView, sortRows, SORTS, stateOf, viewCounts, visibleRows, type GridSort,
  type GridState, type SavedView,
} from "./gridModel";
import { dateText } from "./eventDates";
import { EventsFor, ListDisplay, type Archived, type Mode } from "./ListOptions";
import { SavedViewsTabs } from "./SavedViewsPanel";
import { eventMenuItems } from "./chronologyMenus";
import { AddAccountForm, NewEventForm } from "./EventForms";
import { timelineUrl, type CompareMode, type SourceRef, type Timeline } from "./types";

type RightTab = "event" | "account" | "new";

/*
 * Chronology: /c/:code/chronology
 *   ?view=case|claim|person   ?claim=A12   ?party=<party id>   ?compare=C2,C3   ?mode=strict
 *   ?saved=ID                 open one of the person's saved views
 *   ?evidence=EV-0042         the events that cite one file
 *   ?event=ID                 select (and scroll to) one event (search hits land here)
 *
 * No left panel. Top: the ready-made and saved views as tabs with counts (starred first).
 * Centre: one filter bar (search, filter pills, "Events for", Sort and Display: compared cases, archived events, row
 * height, columns), then the facts grid (months as headings, inline edit, bulk bar).
 * Right: the selected event with its accounts, plus the add-account and new-event forms.
 */
export function ChronologyPage() {
  const { code = "" } = useParams();
  return <Chronology key={code} code={code} />;
}

function Chronology({ code }: { code: string }) {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  // An address can name a view this list does not have. It then shows the case, not an endless wait.
  const named = (["case", "claim", "person"] as Mode[]).find((m) => m === params.get("view"));
  const mode: Mode = named ?? (params.get("claim") ? "claim" : params.has("party") || params.has("party_group") ? "person" : "case");
  const claim = mode === "claim" ? params.get("claim") ?? undefined : undefined;
  const partyFilter = mode === "person" ? readPartyFilters(params) : EMPTY_PARTY_SELECTION;
  const hasPartyFilter = partyFilter.party_ids.length > 0 || partyFilter.group_ids.length > 0;
  const compare = (params.get("compare") ?? "").split(",").filter(Boolean);
  const compareMode: CompareMode = params.get("mode") === "strict" ? "strict" : "all";
  const selectedId = Number(params.get("event")) || undefined;
  const [archived, setArchived] = useState<Archived>("hide");
  const [rightTab, setRightTab] = useState<RightTab>("event");
  // Ticked rows, in the order they were ticked (the first is the base of a merge).
  const [ticked, setTicked] = useState<number[]>([]);
  // The last bulk change and its Undo; cleared when other rows are ticked.
  const [lastChange, setLastChange] = useState<LastChange>();
  const tick = (ids: number[]) => {
    setTicked(ids);
    setLastChange(undefined);
  };

  // Bumped by actions that need the right panel (New event, Add account) so it opens.
  const [revealCount, setRevealCount] = useState(0);
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const { bind, menu } = useContextMenuAt();
  const share = useMutation({
    mutationFn: ({ id, to }: { id: number; to: string }) =>
      api(`proceedings/${code}/events/${id}/share`, { method: "POST", body: JSON.stringify({ to }) }),
    onSuccess: (_, v) => {
      qc.invalidateQueries({ queryKey: ["chronology"] });
      message.success(`Event linked to ${v.to}. Its accounts appear there only where their sources are permitted.`);
    },
    onError: (e: Error) => message.error(e.message),
  });

  function update(next: Record<string, string | undefined>, replace = false) {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) {
      if (v) p.set(k, v);
      else p.delete(k);
    }
    setParams(p, { replace });
  }

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const claims = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
  });
  const url = timelineUrl(code, { claim, parties: partyFilter, compare, compareMode, archived });
  const timeline = useQuery({
    queryKey: ["chronology", code, url],
    queryFn: () => api<Timeline>(url),
    enabled: mode === "case" || (mode === "claim" && !!claim) || mode === "person",
  });
  // Person choices come from the unfiltered case view.
  const caseView = useQuery({
    queryKey: ["chronology", code, timelineUrl(code)],
    queryFn: () => api<Timeline>(timelineUrl(code)),
    enabled: mode === "person",
  });
  const casePeople = (caseView.data?.party_options ?? []).map((person) => ({
    ...person, role: person.role_code, role_label: person.role,
  }));
  const knownPeople = new Set(casePeople.map((person) => person.id));
  const otherPeople = (caseView.data?.parties ?? []).filter((person) => !knownPeople.has(person.id));

  const multiCase = compare.length > 0;
  const all = useMemo(() => timeline.data?.events ?? [], [timeline.data]);
  const selected = all.find((e) => e.id === selectedId);
  const known = useMemo(() => new Set(all.map((e) => e.id)), [all]);

  // Saved views and what the grid shows now (filters, columns, sort, row height, search).
  const views = useQuery({ queryKey: viewsKey(code), queryFn: () => gridApi.views(code) });
  const [activeId, setActiveId] = useState<number | null | undefined>(undefined);
  const [draft, setDraft] = useState<GridState | null>(null);
  const [plain, setPlain] = useListSetting<GridState>("ChronologyGrid:all", EMPTY_STATE);
  const oldOrder = legacySort(params.get("order"));
  useEffect(() => {
    // An old ?order=desc link opens "All events" in that order; the parameter is then dropped.
    if (!oldOrder) return;
    setActiveId(null);
    setDraft(null);
    setPlain((current) => ({ ...current, sort: oldOrder }));
    update({ order: undefined }, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [oldOrder]);
  const cited = params.get("evidence");
  useEffect(() => {
    // "Events" in the Files list: the events that cite one file. It becomes an ordinary filter; the parameter is dropped.
    if (!cited) return;
    openView(undefined);
    setPlain((now) => ({ ...now, q: "", filters: [{ field: "source", op: "any", values: [cited] }] }));
    update({ evidence: undefined }, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cited]);
  const savedParam = Number(params.get("saved")) || undefined;
  useEffect(() => {
    // The list opens on the view a link names (?saved=), else on the starred one.
    if (!views.data) return;
    const linked = savedParam && views.data.find((v) => v.id === savedParam);
    if (linked) openView(linked);
    else if (activeId === undefined) setActiveId(openingView(views.data)?.id ?? null);
    if (savedParam) update({ saved: undefined }, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [views.data, activeId, savedParam]);
  const active = views.data?.find((v) => v.id === activeId);
  const grid: GridState = draft ?? (active ? stateOf(active.definition) : plain);
  function setGrid(next: GridState) {
    // An own order is kept only in a saved view; until then it stays here, beside "All events" as it was.
    if (active || next.sort === "custom") return setDraft(next);
    setDraft(null);
    setPlain(next);
  }
  function openView(view: SavedView | undefined) {
    setActiveId(view?.id ?? null);
    setDraft(null);
    setTicked([]);
  }
  const builtIn = active ? undefined : builtInOf(grid);
  const builtInCounts = useMemo(() => Object.fromEntries(BUILT_IN.map((b) => [b.key, visibleRows(all, code, b.filters).length])),
    [all, code]);
  function openAll(view: SavedView | undefined) {
    // "All events" leaves a ready-made view; its columns and order stay as they are.
    if (!view && builtIn) setPlain((now) => ({ ...now, filters: [] }));
    openView(view);
  }
  function openBuiltIn(key: string) {
    const found = BUILT_IN.find((b) => b.key === key);
    if (!found) return;
    openView(undefined);
    setPlain((now) => ({ ...now, q: "", filters: found.filters }));
  }
  const rows = useMemo(() => sortRows(visibleRows(all, code, grid.filters, grid.q), grid.sort, grid.order), [all, code, grid]);
  const counts = useMemo(() => viewCounts(views.data ?? [], all, code), [views.data, all, code]);
  const tagList = useQuery({ queryKey: ["tags"], queryFn: () => api<{ name: string }[]>("tags") });
  const claimOptions = (claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} ${c.title}` }));
  const people = timeline.data?.party_options ?? [];
  const tagNames = [...new Set([...(tagList.data ?? []).map((t) => t.name), ...all.flatMap((e) => e.tags ?? [])])].sort();
  const fields = filterFields({
    issues: claimOptions,
    people: [...people, ...(timeline.data?.parties ?? []).filter((p) => !people.some((o) => o.id === p.id))]
      .map((p) => ({ value: String(p.id), label: p.name })),
    tags: tagNames,
    sources: [...new Set(all.flatMap((e) => e.accounts.flatMap((a) => (a.source ? [a.source.label] : []))))].sort(),
  });
  // Keep only ticks on rows still shown.
  const shownIds = useMemo(() => new Set(rows.map((r) => r.id)), [rows]);
  const tickedShown = ticked.filter((id) => shownIds.has(id));

  // "My own order" starts from what the list shows; any other sort drops it.
  const ownOrder = grid.sort === "custom";
  const rowIds = rows.map((r) => r.id);
  const setSort = (sort: GridSort) => setGrid({ ...grid, sort, order: sort === "custom" ? placeRows([], rowIds, [], "top") : undefined });
  const move = (ids: number[], to: Place<number>) => setGrid({ ...grid, order: placeRows(grid.order ?? [], rowIds, ids, to) });
  const withTicked = (id: number) => (tickedShown.includes(id) ? tickedShown : [id]);
  const rowOrder = useRowOrder<number>(ownOrder, (id, to) => move(withTicked(id), to));

  // The table always fits: less-used columns step aside beside the details or in a narrow window, and come back.
  const [room, setRoom] = useState(0);
  const watchRoom = useCallback((element: HTMLDivElement | null) => {
    if (!element) return;
    const resize = new ResizeObserver(([entry]) => setRoom(Math.floor(entry.contentRect.width)));
    resize.observe(element);
    return () => resize.disconnect();
  }, []);
  const fitted = useMemo(() => fitLayout(grid.layout, room && room - (ownOrder ? 60 : 44)), [grid.layout, room, ownOrder]);

  // Land on ?event= (search hits): centre it once, then keep later selections in view.
  const landed = useRef(false);
  useEffect(() => {
    if (!selectedId || !timeline.data) return;
    const el = document.getElementById(`event-${selectedId}`);
    el?.scrollIntoView({ block: landed.current ? "nearest" : "center" });
    landed.current = true;
  }, [selectedId, timeline.data]);

  function openSource(src: SourceRef, inCase: string) {
    const q = new URLSearchParams({ v: String(src.version), page: String(src.page_start ?? 1), anchor: String(src.anchor_id) });
    navigate(`/c/${inCase}/read/${encodeURIComponent(src.label)}?${q}`);
  }

  // A click (or a link) opens the event on the right; moving keyboard focus through the grid only selects it, so
  // on a narrow window (one panel at a time) the list stays in view.
  const [openedAt, setOpenedAt] = useState(0);
  const [openedOnLoad] = useState(selectedId);
  function select(id: number, reveal = true) {
    if (id !== selectedId) update({ event: String(id) }, true);
    setRightTab("event");
    if (reveal) setOpenedAt((n) => n + 1);
  }

  function openTab(tab: RightTab) {
    setRightTab(tab);
    setRevealCount((n) => n + 1);
  }

  const others = (proceedings.data ?? []).filter((p) => p.code !== code);
  const disputed = all.filter((e) => e.disputed).length;

  const everyone = [...casePeople, ...otherPeople];
  const showArchived = (next: Archived) => { setArchived(next); setTicked([]); };
  // What Display changes about which events are listed also shows as a pill, so nothing narrows the list unseen.
  const optionPills = [
    ...(multiCase ? [{ key: "compare", text: `Compare with: ${compare.join(", ")}${compareMode === "strict" ? ` (only what ${code} sees)` : ""}`,
      onRemove: () => update({ compare: undefined, mode: undefined }) }] : []),
    ...(archived !== "hide" ? [{ key: "archived", text: archived === "only" ? "Archived events only" : "Archived events shown",
      onRemove: () => showArchived("hide") }] : []),
  ];
  const clearable = !!(grid.q.trim() || grid.filters.length || mode !== "case" || multiCase || archived !== "hide");
  const clearAll = () => {
    setGrid({ ...grid, q: "", filters: [] });
    update({ view: undefined, claim: undefined, party: undefined, party_group: undefined, compare: undefined, mode: undefined, event: undefined });
    if (archived !== "hide") showArchived("hide");
  };

  const filterBar = (
    <div className="vb-bar">
      <FilterBar label="Filters on the events"
        search={{ value: grid.q, onChange: (q) => setGrid({ ...grid, q }), label: "Search events", placeholder: "Search events" }}
        rows={{ fields, value: grid.filters, onChange: (filters) => setGrid({ ...grid, filters }) }}
        pills={optionPills} onClearAll={clearable ? clearAll : undefined}
        trailing={<>
          <span className="vb-lead"><EventsFor code={code} mode={mode} claim={claim} claims={claims.data ?? []} people={everyone} parties={partyFilter}
            params={params} setParams={setParams} update={update} /></span>
          <span className="vb-count" role="status" aria-live="polite">{countLine(rows.length, all.length, ["event", "events"])}</span>
          <PickMenu label="Sort" hideLabel value={grid.sort} options={SORTS} onChange={setSort} />
          <ListDisplay code={code} others={others} compare={compare} compareMode={compareMode} archived={archived}
            onArchived={showArchived} layout={grid.layout} onLayout={(layout) => setGrid({ ...grid, layout })}
            aside={fitted.aside} update={update} />
        </>} />
    </div>
  );

  const centre =
    mode === "claim" && !claim ? (
      <EmptyState title="Choose an allegation">Under “Events for”, pick the allegation whose events you want to see.</EmptyState>
    ) : mode === "person" && !hasPartyFilter ? (
      <EmptyState title="Choose a person or group">Under “Events for”, pick whose events you want: those they took part in or gave an account of.</EmptyState>
    ) : timeline.isPending ? (
      <div className="u5-pad"><Skeleton active /></div>
    ) : timeline.isError ? (
      <div className="u5-pad">
        <Alert type="error" title="Could not load the chronology" description={timeline.error.message} />
      </div>
    ) : all.length === 0 && archived !== "only" && mode === "case" ? (
      <EmptyState title="No events yet" actions={<Button icon={<PlusOutlined />} onClick={() => openTab("new")}>New event</Button>}>
        The chronology lists what happened, each event with its date and the pages that show it.
      </EmptyState>
    ) : (
      <>
        <ChronologyGrid
          code={code} rows={rows} total={all.length} layout={fitted.layout}
          onResize={(key, width) => setGrid({ ...grid, layout: { ...grid.layout, widths: { ...grid.layout.widths, [key]: width } } })}
          sort={grid.sort} onSort={setSort} grip={ownOrder ? rowOrder.grip : undefined}
          selectedId={selectedId} onSelect={select}
          ticked={tickedShown} onTick={tick}
          claims={claimOptions} people={people} tags={tagNames}
          rowProps={(e) => ({ ...rowOrder.rowProps(e.id), ...bind(() => [
            ...(ownOrder ? [moveItems(e.id, { shown: rowIds, moving: withTicked(e.id), onMove: move,
              others: tickedShown.includes(e.id) ? [] : tickedShown })] : []),
            ...eventMenuItems(code, e, others, {
              onOpen: () => select(e.id),
              onAddAccount: () => {
                select(e.id);
                openTab("account");
              },
              onShare: (to) => share.mutate({ id: e.id, to }),
              message,
            }),
          ]) })}
        />
        {(tickedShown.length > 0 || lastChange) && (
          <BulkBar code={code} ids={tickedShown} rows={all} claims={claimOptions} people={people} tags={tagNames}
            archivedView={archived === "only"} onClear={() => setTicked([])} last={lastChange} setLast={setLastChange} />
        )}
      </>
    );

  const canAdd = !!selected && selected.cases.includes(code);

  return (
    <Workspace
      id="chronology"
      reveal={{ right: openedOnLoad || openedAt || revealCount ? `${openedAt}-${revealCount}` : undefined }}
      right={{
        label: "Event",
        activeTab: rightTab === "account" && !canAdd ? "event" : rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
        popOut: selected ? { kind: "event", code, id: String(selected.id) } : undefined,
        tabs: [
          {
            key: "event",
            label: "Event",
            children: selected ? (
              <EventDetail
                event={selected}
                code={code}
                multiCase={multiCase}
                others={others}
                known={known}
                onOpenSource={openSource}
                onAddAccount={() => openTab("account")}
                onShare={(to) => share.mutate({ id: selected.id, to })}
                onSelect={select}
              />
            ) : (
              <p className="u5-hint">
                Select an event. Each event appears once; later accounts and competing versions sit under the event they
                describe.
              </p>
            ),
          },
          // "Add account" appears with an event that can take one; "New event" while its form is in use
          // (the toolbar button opens it), so no tab leads to an empty prompt.
          ...(canAdd
            ? [
                {
                  key: "account",
                  label: "Add account",
                  children: (
                    <div className="u5-pad">
                      <p className="chr-form-for"><b>{dateText(selected.date_label)}</b> {selected.description}</p>
                      <AddAccountForm
                        key={selected.id}
                        code={code}
                        event={selected}
                        parties={timeline.data?.party_options ?? []}
                        onDone={() => setRightTab("event")}
                      />
                    </div>
                  ),
                },
              ]
            : []),
          ...(rightTab === "new"
            ? [
                {
                  key: "new",
                  label: "New event",
                  children: (
                    <div className="u5-pad">
                      <NewEventForm
                        key={claim ?? ""}
                        code={code}
                        claims={claims.data}
                        claim={claim}
                        onDone={(e) => select(e.id)}
                      />
                    </div>
                  ),
                },
              ]
            : []),
        ],
      }}
    >
      <PageHeader title="Chronology" sub={timeline.data && [
        countLine(all.length, all.length, ["event", "events"]), disputed ? `${disputed} disputed` : "",
        multiCase ? `comparing ${[code, ...compare].join(", ")}` : ""].filter(Boolean).join(" · ")}
        actions={<Button type="primary" icon={<PlusOutlined />} onClick={() => openTab("new")}>New event</Button>} />
      <SavedViewsTabs code={code} views={views.data ?? []} counts={counts} total={all.length} active={active}
        builtIn={builtIn} builtInCounts={builtInCounts} onBuiltIn={openBuiltIn}
        state={grid} onOpen={openAll} onDiscard={() => (active || draft ? setDraft(null) : setPlain(EMPTY_STATE))} />
      {filterBar}
      <div id="chronology-grid" ref={watchRoom} className="chr-scroll chr-scroll--grid">{centre}</div>
      {menu}
    </Workspace>
  );
}
