import { DoubleLeftOutlined, DoubleRightOutlined, PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Radio, Segmented, Select, Skeleton, Tooltip } from "antd";
import { Fragment, useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type ClaimRow, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import "./chronology.css";
import { disputedText, EventDetail, KindFlag } from "./EventDetail";
import { eventMenuItems } from "./chronologyMenus";
import { AddAccountForm, NewEventForm } from "./EventForms";
import { timelineUrl, type ChronEvent, type CompareMode, type SourceRef, type Timeline } from "./types";

type Mode = "case" | "claim" | "person";
type RightTab = "event" | "account" | "new";

/*
 * Chronology: /c/:code/chronology
 *   ?view=case|claim|person   ?claim=A12   ?party=<party id>   ?compare=C2,C3   ?mode=strict
 *   ?event=ID                 select (and scroll to) one event (search hits land here)
 *   ?order=desc               newest first
 *
 * Left: view, compare, kind and order. Centre: the timeline as dense rows.
 * Right: the selected event with its accounts, plus the add-account and new-event forms.
 */
export function ChronologyPage() {
  const { code = "" } = useParams();
  return <Chronology key={code} code={code} />;
}

function Chronology({ code }: { code: string }) {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const mode = (params.get("view") as Mode) || (params.get("claim") ? "claim" : params.get("party") ? "person" : "case");
  const claim = mode === "claim" ? params.get("claim") ?? undefined : undefined;
  const party = mode === "person" ? Number(params.get("party")) || undefined : undefined;
  const compare = (params.get("compare") ?? "").split(",").filter(Boolean);
  const compareMode: CompareMode = params.get("mode") === "strict" ? "strict" : "all";
  const selectedId = Number(params.get("event")) || undefined;
  const desc = params.get("order") === "desc";
  const [kindFilter, setKindFilter] = useState<"all" | "core" | "context">("all");
  const [rightTab, setRightTab] = useState<RightTab>("event");
  // Resizable & collapsible Date and Details columns (persisted per browser).
  const DATE_DEFAULT = 220;
  const DATE_MIN = 120;
  const DATE_MAX = 460;
  const META_DEFAULT = 200;
  const META_MIN = 120;
  const META_MAX = 360;
  const COLLAPSED_W = 36;

  interface ColPrefs {
    dateWidth: number;
    metaWidth: number;
    dateCollapsed: boolean;
    metaCollapsed: boolean;
  }

  const [cols, setCols] = useState<ColPrefs>(() => {
    const fallback: ColPrefs = {
      dateWidth: DATE_DEFAULT,
      metaWidth: META_DEFAULT,
      dateCollapsed: false,
      metaCollapsed: false,
    };
    try {
      const raw = localStorage.getItem("caseorg:chrCols");
      if (raw) {
        const parsed = JSON.parse(raw) as Partial<ColPrefs>;
        return {
          dateWidth: Number.isFinite(parsed.dateWidth)
            ? Math.max(DATE_MIN, Math.min(DATE_MAX, Number(parsed.dateWidth)))
            : DATE_DEFAULT,
          metaWidth: Number.isFinite(parsed.metaWidth)
            ? Math.max(META_MIN, Math.min(META_MAX, Number(parsed.metaWidth)))
            : META_DEFAULT,
          dateCollapsed: Boolean(parsed.dateCollapsed),
          metaCollapsed: Boolean(parsed.metaCollapsed),
        };
      }
      const legacy = Number(localStorage.getItem("caseorg:chrDateColWidth"));
      if (Number.isFinite(legacy) && legacy >= DATE_MIN && legacy <= DATE_MAX) {
        return { ...fallback, dateWidth: legacy };
      }
    } catch {
      /* ignore storage errors */
    }
    return fallback;
  });

  function updateCols(patch: Partial<ColPrefs>) {
    setCols((prev) => {
      const next = { ...prev, ...patch };
      try {
        localStorage.setItem("caseorg:chrCols", JSON.stringify(next));
      } catch {
        /* ignore */
      }
      return next;
    });
  }

  function startColResize(which: "date" | "meta", ev: ReactPointerEvent<HTMLDivElement>) {
    ev.preventDefault();
    const startX = ev.clientX;
    const startW = which === "date" ? cols.dateWidth : cols.metaWidth;
    const min = which === "date" ? DATE_MIN : META_MIN;
    const max = which === "date" ? DATE_MAX : META_MAX;
    const dir = which === "date" ? 1 : -1;
    const onMove = (e: PointerEvent) => {
      const nextW = Math.max(min, Math.min(max, Math.round(startW + (e.clientX - startX) * dir)));
      updateCols(which === "date" ? { dateWidth: nextW, dateCollapsed: false } : { metaWidth: nextW, metaCollapsed: false });
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  function onResizerKey(which: "date" | "meta", e: KeyboardEvent<HTMLDivElement>) {
    const step = e.shiftKey ? 48 : 16;
    const min = which === "date" ? DATE_MIN : META_MIN;
    const max = which === "date" ? DATE_MAX : META_MAX;
    const cur = which === "date" ? cols.dateWidth : cols.metaWidth;
    const dir = which === "date" ? 1 : -1;
    let next: number | null = null;
    if (e.key === "ArrowRight") next = cur + step * dir;
    else if (e.key === "ArrowLeft") next = cur - step * dir;
    else if (e.key === "Home") next = min;
    else if (e.key === "End") next = max;
    else if (e.key === "Enter") {
      e.preventDefault();
      updateCols(which === "date" ? { dateWidth: DATE_DEFAULT } : { metaWidth: META_DEFAULT });
      return;
    }
    if (next !== null) {
      e.preventDefault();
      const clamped = Math.max(min, Math.min(max, next));
      updateCols(which === "date" ? { dateWidth: clamped } : { metaWidth: clamped });
    }
  }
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
  const url = timelineUrl(code, { claim, party, compare, compareMode });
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

  const multiCase = compare.length > 0;
  const all = useMemo(() => timeline.data?.events ?? [], [timeline.data]);
  const events = useMemo(() => {
    const shown = all.filter((e) => kindFilter === "all" || e.kind === kindFilter);
    const dated = shown.filter((e) => e.dated);
    if (desc) dated.reverse();
    return { dated, unknown: shown.filter((e) => !e.dated) };
  }, [all, kindFilter, desc]);
  const selected = all.find((e) => e.id === selectedId);
  const known = useMemo(() => new Set(all.map((e) => e.id)), [all]);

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

  function select(id: number) {
    update({ event: String(id) }, true);
    setRightTab("event");
  }

  function openTab(tab: RightTab) {
    setRightTab(tab);
    setRevealCount((n) => n + 1);
  }

  const others = (proceedings.data ?? []).filter((p) => p.code !== code);
  const disputed = all.filter((e) => e.disputed).length;
  const counts = {
    all: all.length,
    core: all.filter((e) => e.kind === "core").length,
    context: all.filter((e) => e.kind === "context").length,
  };

  const groups: { key: string; title: string; items: ChronEvent[]; hint?: string }[] = [];
  if (mode === "claim" && claim) {
    groups.push(
      { key: "core", title: "Core events", items: events.dated.filter((e) => e.claim_role === "core") },
      { key: "earlier", title: "Earlier context", items: events.dated.filter((e) => e.claim_role === "earlier_context") },
      { key: "later", title: "Later context", items: events.dated.filter((e) => e.claim_role === "later_context") },
    );
  } else {
    groups.push({ key: "dated", title: desc ? "Newest first" : "In date order", items: events.dated });
  }
  groups.push({
    key: "unknown",
    title: "Date unknown",
    items: events.unknown,
    hint: "Kept apart so no date is invented for sorting.",
  });

  // ↑/↓ move through the rows; the focused row is selected.
  function onListKey(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const rows = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>(".chr-hit"));
    if (!rows.length) return;
    e.preventDefault();
    const at = rows.indexOf(document.activeElement as HTMLButtonElement);
    const next = rows[Math.max(0, Math.min(rows.length - 1, at < 0 ? 0 : at + (e.key === "ArrowDown" ? 1 : -1)))];
    next.focus();
    next.click();
  }

  const row = (e: ChronEvent, i: number, items: ChronEvent[]) => {
    const sameAsPrev = i > 0 && items[i - 1].date_label === e.date_label;
    const lastOfDate = i === items.length - 1 || items[i + 1].date_label !== e.date_label;
    // Semantic table row so the Date, Event, and Details columns never overlap at any width.
    return (
      <tr
        key={e.id}
        id={`event-${e.id}`}
        className={`chr-row${lastOfDate ? " date-end" : ""}`}
        aria-current={e.id === selectedId ? "true" : undefined}
        onClick={() => select(e.id)}
        {...bind(() =>
          eventMenuItems(code, e, others, {
            onOpen: () => select(e.id),
            onAddAccount: () => {
              select(e.id);
              openTab("account");
            },
            onShare: (to) => share.mutate({ id: e.id, to }),
            message,
          }),
        )}
      >
        <td
          className={`chr-date${cols.dateCollapsed ? " is-collapsed" : ""}`}
          title={cols.dateCollapsed ? e.date_label : undefined}
          aria-hidden
        >
          {cols.dateCollapsed ? (sameAsPrev ? "" : "·") : sameAsPrev ? "" : e.date_label}
        </td>
        <td className="chr-desc">
          <button
            type="button"
            className="chr-hit"
            aria-current={e.id === selectedId ? "true" : undefined}
            aria-label={`${e.date_label}: ${e.description}`}
          >
            {e.description}
          </button>
        </td>
        <td className={`chr-meta-cell${cols.metaCollapsed ? " is-collapsed" : ""}`}>
          {cols.metaCollapsed ? (
            <span
              className="chr-meta-collapsed"
              title={`${e.kind_label}${e.disputed ? ` · ${disputedText(e)}` : ""} · ${e.account_count} account${e.account_count === 1 ? "" : "s"}`}
              aria-hidden
            >
              <span className={`dot ${e.disputed ? "u5-dot-warn" : e.kind === "core" ? "u5-dot-core" : "u5-dot-context"}`} />
            </span>
          ) : (
            <span className="chr-meta">
              <span className="chr-meta-info" aria-hidden>
                <KindFlag event={e} />
                {e.disputed && (
                  <span className="u5-flag" title={disputedText(e)}>
                    <span className="dot u5-dot-warn" />
                    Disputed
                  </span>
                )}
                <span className="num" title={`${e.account_count} account${e.account_count === 1 ? "" : "s"}`}>
                  {e.account_count} acc.
                </span>
              </span>
              {multiCase && (
                <span className="chr-cases">
                  {e.cases.map((c, i) => (
                    <Fragment key={c}>
                      {i > 0 && " "}
                      <RefLink to={`/c/${c}/chronology`} title={`Open the chronology of ${c}`}>
                        {c}
                      </RefLink>
                    </Fragment>
                  ))}
                </span>
              )}
            </span>
          )}
        </td>
      </tr>
    );
  };

  const centre =
    mode === "claim" && !claim ? (
      <p className="u5-hint" style={{ padding: "12px 16px" }}>Choose an allegation on the left to see its timeline.</p>
    ) : mode === "person" && !party ? (
      <p className="u5-hint" style={{ padding: "12px 16px" }}>
        Choose a person or party on the left to see the events they took part in or gave an account of.
      </p>
    ) : timeline.isPending ? (
      <div style={{ padding: 16 }}>
        <Skeleton active />
      </div>
    ) : timeline.isError ? (
      <div style={{ padding: 16 }}>
        <Alert type="error" title="Could not load the chronology" description={timeline.error.message} />
      </div>
    ) : (
      <div onKeyDown={onListKey}>
        <table className="chr-table" aria-label={`${code} chronology`}>
          <colgroup>
            <col className="chr-col-date" style={{ width: cols.dateCollapsed ? COLLAPSED_W : cols.dateWidth }} />
            <col className="chr-col-desc" />
            <col className="chr-col-meta" style={{ width: cols.metaCollapsed ? COLLAPSED_W : cols.metaWidth }} />
          </colgroup>
          <thead>
            <tr className="chr-col-head">
              <th scope="col" className={`chr-th-date${cols.dateCollapsed ? " is-collapsed" : ""}`}>
                <div className="chr-th-inner">
                  {!cols.dateCollapsed && <span>Date</span>}
                  <Tooltip title={cols.dateCollapsed ? "Expand Date column" : "Collapse Date column"}>
                    <button
                      type="button"
                      className="chr-col-toggle"
                      aria-label={cols.dateCollapsed ? "Expand Date column" : "Collapse Date column"}
                      aria-expanded={!cols.dateCollapsed}
                      onClick={() => updateCols({ dateCollapsed: !cols.dateCollapsed })}
                    >
                      {cols.dateCollapsed ? <DoubleRightOutlined /> : <DoubleLeftOutlined />}
                    </button>
                  </Tooltip>
                </div>
                {!cols.dateCollapsed && (
                  <div
                    role="separator"
                    tabIndex={0}
                    aria-orientation="vertical"
                    aria-label="Resize Date column"
                    aria-valuemin={DATE_MIN}
                    aria-valuemax={DATE_MAX}
                    aria-valuenow={cols.dateWidth}
                    title="Drag to resize Date column (double-click to reset)"
                    className="chr-col-resizer chr-col-resizer--right"
                    onPointerDown={(ev) => startColResize("date", ev)}
                    onDoubleClick={() => updateCols({ dateWidth: DATE_DEFAULT })}
                    onKeyDown={(ev) => onResizerKey("date", ev)}
                  />
                )}
              </th>
              <th scope="col">Event</th>
              <th scope="col" className={`chr-th-meta${cols.metaCollapsed ? " is-collapsed" : ""}`}>
                {!cols.metaCollapsed && (
                  <div
                    role="separator"
                    tabIndex={0}
                    aria-orientation="vertical"
                    aria-label="Resize Details column"
                    aria-valuemin={META_MIN}
                    aria-valuemax={META_MAX}
                    aria-valuenow={cols.metaWidth}
                    title="Drag to resize Details column (double-click to reset)"
                    className="chr-col-resizer chr-col-resizer--left"
                    onPointerDown={(ev) => startColResize("meta", ev)}
                    onDoubleClick={() => updateCols({ metaWidth: META_DEFAULT })}
                    onKeyDown={(ev) => onResizerKey("meta", ev)}
                  />
                )}
                <div className="chr-th-inner chr-th-inner--right">
                  <Tooltip title={cols.metaCollapsed ? "Expand Details column" : "Collapse Details column"}>
                    <button
                      type="button"
                      className="chr-col-toggle"
                      aria-label={cols.metaCollapsed ? "Expand Details column" : "Collapse Details column"}
                      aria-expanded={!cols.metaCollapsed}
                      onClick={() => updateCols({ metaCollapsed: !cols.metaCollapsed })}
                    >
                      {cols.metaCollapsed ? <DoubleLeftOutlined /> : <DoubleRightOutlined />}
                    </button>
                  </Tooltip>
                  {!cols.metaCollapsed && <span>Details</span>}
                </div>
              </th>
            </tr>
          </thead>
          {groups.map((g) => (
            <tbody key={g.key} aria-label={g.title}>
              <tr className="chr-group-row">
                <th colSpan={3} scope="colgroup">
                  <div className="chr-group-head">
                    {g.title} <span className="num">{g.items.length}</span>
                    {g.hint && g.items.length > 0 && <span className="muted">{g.hint}</span>}
                  </div>
                </th>
              </tr>
              {g.items.length === 0 ? (
                <tr>
                  <td colSpan={3} className="chr-group-empty">None.</td>
                </tr>
              ) : (
                g.items.map((e, i, items) => row(e, i, items))
              )}
            </tbody>
          ))}
        </table>
      </div>
    );

  const left = (
    <div className="chr-left">
      <PanelSection title="View">
        <Segmented
          block
          aria-label="Timeline view"
          value={mode}
          onChange={(v) => update({ view: v as string, claim: undefined, party: undefined, event: undefined })}
          options={[
            { value: "case", label: "Case" },
            { value: "claim", label: "Claim" },
            { value: "person", label: "Person" },
          ]}
        />
        {mode === "claim" && (
          <Select
            showSearch
            aria-label="Allegation"
            placeholder="Choose an allegation"
            value={claim}
            optionFilterProp="label"
            onChange={(v) => update({ claim: v })}
            options={(claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
          />
        )}
        {mode === "person" && (
          <Select
            aria-label="Person"
            placeholder="Choose a person or party"
            value={party}
            onChange={(v) => update({ party: String(v) })}
            options={(caseView.data?.parties ?? []).map((p) => ({ value: p.id, label: p.name }))}
          />
        )}
      </PanelSection>
      <PanelSection title="Compare" count={compare.length || undefined}>
        <Select
          mode="multiple"
          aria-label="Compare with cases"
          placeholder="Compare with cases"
          value={compare}
          onChange={(v: string[]) => update({ compare: v.join(",") || undefined })}
          options={others.map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` }))}
        />
        {multiCase && (
          <>
            <Radio.Group
              aria-label="What to show when comparing"
              value={compareMode}
              onChange={(e) => update({ mode: e.target.value === "strict" ? "strict" : undefined })}
              options={[
                { value: "all", label: "Everything each case sees" },
                { value: "strict", label: `Only what ${code} sees` },
              ]}
            />
            <div className="muted" style={{ fontSize: 12, lineHeight: "16px" }}>
              {compareMode === "strict"
                ? `Only what ${code} may see is shown. The other cases add badges where they share the same event or account; nothing that only they may see appears.`
                : "A shared event is shown once with a badge for each case that links it. Each account carries the badges of the cases whose permitted sources support it; nothing is shown in a case that may not see its source."}
            </div>
          </>
        )}
      </PanelSection>
      <PanelSection title="Kind">
        <Segmented
          block
          aria-label="Kind"
          value={kindFilter}
          onChange={(v) => setKindFilter(v as typeof kindFilter)}
          options={[
            { value: "all", label: <>All <span className="num muted">{counts.all}</span></> },
            { value: "core", label: <>Core <span className="num muted">{counts.core}</span></> },
            { value: "context", label: <>Context <span className="num muted">{counts.context}</span></> },
          ]}
        />
      </PanelSection>
      <PanelSection title="Order">
        <Segmented
          block
          aria-label="Order"
          value={desc ? "desc" : "asc"}
          onChange={(v) => update({ order: v === "desc" ? "desc" : undefined })}
          options={[
            { value: "asc", label: "Oldest first" },
            { value: "desc", label: "Newest first" },
          ]}
        />
      </PanelSection>
    </div>
  );

  const canAdd = !!selected && selected.cases.includes(code);

  return (
    <Workspace
      id="chronology"
      limits={{ left: { def: 280, min: 230, max: 440 } }}
      reveal={{ right: selectedId || revealCount ? `${selectedId ?? ""}-${revealCount}` : undefined }}
      left={{ title: "Chronology", label: "Chronology views and filters", content: left }}
      right={{
        label: "Event",
        activeTab: rightTab === "account" && !canAdd ? "event" : rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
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
                      <div style={{ marginBottom: 8 }}>
                        <span className="num" style={{ fontWeight: 600 }}>{selected.date_label}</span>{" "}
                        <span className="muted">{selected.description}</span>
                      </div>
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
      <Toolbar>
        <h1 className="chr-title">{code} chronology</h1>
        {timeline.data ? (
          <span className="muted u5-tb-fill">
            <span className="num">{all.length}</span> event{all.length === 1 ? "" : "s"}
            {disputed > 0 && (
              <>
                {" · "}
                <span className="num">{disputed}</span> with competing versions or differing dates
              </>
            )}
            {multiCase && <> · comparing {[code, ...compare].join(", ")}</>}
          </span>
        ) : (
          <span style={{ flex: 1 }} />
        )}
        <Button type="primary" size="small" icon={<PlusOutlined />} onClick={() => openTab("new")}>
          New event
        </Button>
      </Toolbar>
      <div className="chr-scroll">{centre}</div>
      {menu}
    </Workspace>
  );
}
