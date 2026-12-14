import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { CloseOutlined, DownOutlined, PlusOutlined, RightOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Segmented, Select, Spin, Tag, Tooltip, type InputRef } from "antd";
import { forwardRef, useCallback, useRef, useState, type KeyboardEvent } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { AliasForm, AliasList, ExhibitForm, ExhibitList } from "./CaseLabels";
import { ChatExhibitCopies, useChatExhibitCopies } from "./ChatExhibitCopies";
import { AddLeavesForm, EditionDetails, Field, LeafDetails, LeafMap, StatusDot, useEditionRefresh } from "./EditionPanel";
import { CandidateDetails, FieldLookup, LookupBox, LookupResults } from "./PaperLookup";
import { useBinderMenus } from "./binderMenus";
import { PrintIndex } from "./PrintIndex";
import {
  RECORD_PROFILE_OPTIONS,
  type AliasRow,
  type BinderRow,
  type Candidate,
  type EditionDetail,
  type EditionSummary,
  type ExhibitRow,
  type RecordProfile,
  type ResolveResult,
} from "./types";
import "./binders.css";

/*
 * Binder desk: /c/:code/binders
 *   ?q=        current paper lookup (forward or reverse)
 *   ?edition=  edition shown in the leaf map
 *   ?print=    print-friendly private index of that edition (opened in a new tab)
 *   ?export=1  open the Edition tab with that frozen edition's hearing pack export dialog
 *   ?copies=1  open on the list of exhibit copies of chat messages
 */
export function BinderDeskPage() {
  const { code = "" } = useParams();
  const [params] = useSearchParams();
  const print = Number(params.get("print"));
  if (print) {
    return (
      <div style={{ position: "absolute", inset: 0, overflow: "auto", background: "#fff" }}>
        <PrintIndex code={code} editionId={print} />
      </div>
    );
  }
  return <BinderDesk key={code} code={code} />;
}

type Selection = { kind: "leaf"; id: number } | { kind: "candidate"; candidate: Candidate } | null;
type RightTab = "selection" | "edition" | "add";

/** Binders and lookup (left) · leaf map or lookup results (centre) · leaf, edition and add forms (right). */
function BinderDesk({ code }: { code: string }) {
  const [params, setParams] = useSearchParams();
  const query = params.get("q") ?? "";
  const editionParam = Number(params.get("edition")) || null;
  const [view, setView] = useState<"lookup" | "map" | "copies">(
    params.get("copies") === "1" ? "copies" : query ? "lookup" : "map",
  );
  const [selection, setSelection] = useState<Selection>(null);
  const [rightTab, setRightTab] = useState<RightTab>(() => (params.get("export") === "1" ? "edition" : "selection"));
  const [reveal, setReveal] = useState(() => (params.get("export") === "1" ? 1 : 0));
  const newBinderTitle = useRef<InputRef>(null);

  const binders = useQuery({
    queryKey: ["binders", code],
    queryFn: () => api<BinderRow[]>(`proceedings/${code}/binders`),
  });
  const aliases = useQuery({ queryKey: ["binder-aliases", code], queryFn: () => api<AliasRow[]>(`proceedings/${code}/aliases`) });
  const exhibits = useQuery({ queryKey: ["binder-exhibits", code], queryFn: () => api<ExhibitRow[]>(`proceedings/${code}/exhibits`) });
  const copies = useChatExhibitCopies(code);
  const result = useQuery({
    queryKey: ["binder-resolve", code, query],
    queryFn: () => api<ResolveResult>(`proceedings/${code}/binders/resolve?q=${encodeURIComponent(query)}`),
    enabled: query.trim() !== "",
  });

  const allEditions = (binders.data ?? []).flatMap((b) => b.editions);
  // Without ?edition=, show the newest edition of the first binder that has one (the URL is left as it is).
  const shownEdition =
    editionParam && allEditions.some((e) => e.id === editionParam)
      ? editionParam
      : ((binders.data ?? []).find((b) => b.editions.length > 0)?.editions.at(-1)?.id ?? null);
  const edition = useQuery({
    queryKey: ["binder-edition", code, shownEdition],
    queryFn: () => api<EditionDetail>(`proceedings/${code}/binder-editions/${shownEdition}`),
    enabled: shownEdition != null,
  });
  const refreshEdition = useEditionRefresh(code, shownEdition);
  const shownBinder = binders.data?.find((b) => b.editions.some((e) => e.id === shownEdition));

  function update(next: Record<string, string | null>) {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) {
      if (v) p.set(k, v);
      else p.delete(k);
    }
    setParams(p, { replace: false });
  }

  function open(tab: RightTab) {
    setRightTab(tab);
    setReveal((n) => n + 1);
  }

  function runQuery(q: string) {
    update({ q: q || null });
    setView(q ? "lookup" : "map");
    if (selection?.kind === "candidate") setSelection(null);
  }

  function showEdition(id: number) {
    update({ edition: String(id) });
    setView("map");
    setSelection(null);
  }

  // ---------------------------------------------------------------- context menus
  /** "Export hearing pack…" from an edition's menu: the edition whose export dialog opens once it shows. */
  const [exportFor, setExportFor] = useState<number | null>(null);
  const exportOpened = useCallback(() => setExportFor(null), []);
  const menus = useBinderMenus(code, {
    showEdition,
    editionTab: (id) => {
      if (id !== shownEdition || view !== "map") showEdition(id);
      open("edition");
    },
    addTab: (id) => {
      if (id !== shownEdition || view !== "map") showEdition(id);
      open("add");
    },
    exportPack: (id) => {
      if (id !== shownEdition || view !== "map") showEdition(id);
      setExportFor(id);
      open("edition");
    },
    selectLeaf: (id) => {
      setSelection({ kind: "leaf", id });
      open("selection");
    },
    findElsewhere: runQuery,
    showCandidate: (c) => {
      update({ edition: String(c.edition_id) });
      setView("map");
      setSelection({ kind: "leaf", id: c.leaf_id });
      open("selection");
    },
  });

  const lookupActive = query.trim() !== "" && view === "lookup";
  const ed = edition.data;
  const leaf = selection?.kind === "leaf" && ed ? ed.leaves.find((l) => l.leaf_id === selection.id) : undefined;

  // ---------------------------------------------------------------- left

  const left = (
    <>
      <LookupBox code={code} query={query} onQuery={runQuery} />
      <PanelSection title="Find by fields" defaultOpen={false}>
        <FieldLookup code={code} onQuery={runQuery} />
      </PanelSection>
      <PanelSection
        title="Binders"
        count={binders.data?.length}
        extra={
          <Tooltip title="New binder">
            <Button
              size="small"
              type="text"
              icon={<PlusOutlined />}
              aria-label="New binder"
              onClick={() => {
                open("add");
                requestAnimationFrame(() => {
                  newBinderTitle.current?.input?.scrollIntoView({ block: "center" });
                  newBinderTitle.current?.focus();
                });
              }}
            />
          </Tooltip>
        }
      >
        {binders.isError && <Alert type="error" title="Could not load binders" description={String(binders.error)} />}
        {binders.isPending ? (
          <Spin style={{ margin: 12 }} />
        ) : (
          <BinderTree
            rows={binders.data ?? []}
            selected={view !== "copies" && (view === "map" || !query) ? shownEdition : null}
            onSelect={showEdition}
            binderMenu={menus.binder}
            editionMenu={menus.edition}
            onBuildFirst={menus.buildFirstEdition}
            building={menus.building}
          />
        )}
      </PanelSection>
      <PanelSection title="Case labels" count={aliases.data?.length}>
        <AliasList code={code} rows={aliases.data ?? []} onQuery={runQuery} />
      </PanelSection>
      <PanelSection title="Exhibits" count={exhibits.data?.length}>
        <ExhibitList code={code} rows={exhibits.data ?? []} onQuery={runQuery} />
      </PanelSection>
      <PanelSection title="Exhibit copies of chats" count={copies.data?.count}>
        <ListRow
          selected={view === "copies"}
          aria-pressed={view === "copies"}
          title="List of copies"
          secondary="Sources, what was printed, changes since"
          onClick={() => setView(view === "copies" ? "map" : "copies")}
        />
      </PanelSection>
    </>
  );

  // ---------------------------------------------------------------- centre

  const toggle = query.trim() !== "" && (
    <Segmented
      size="small"
      aria-label="Show"
      value={view}
      onChange={(v) => setView(v as typeof view)}
      options={[
        { label: "Lookup", value: "lookup" },
        { label: "Leaf map", value: "map", disabled: !shownEdition },
      ]}
    />
  );

  const centre = view === "copies" ? (
    <ChatExhibitCopies code={code} />
  ) : lookupActive ? (
    <>
      <Toolbar>
        <strong>Lookup</strong>
        <span className="mono u4-ell">{query}</span>
        <Tooltip title="Clear the lookup and show the leaf map">
          <Button size="small" type="text" icon={<CloseOutlined />} aria-label="Clear lookup" onClick={() => runQuery("")} />
        </Tooltip>
        <span className="u4-grow" />
        {toggle}
      </Toolbar>
      <div className="u4-scroll">
        <LookupResults
          code={code}
          result={result.data}
          pending={result.isPending}
          error={result.error}
          selected={selection?.kind === "candidate" ? selection.candidate.leaf_id : null}
          onSelect={(c) => {
            setSelection({ kind: "candidate", candidate: c });
            open("selection");
          }}
          menuFor={menus.candidate}
        />
      </div>
    </>
  ) : (
    <>
      <Toolbar>
        {ed ? (
          <>
            <strong className="u4-ell">
              {ed.binder.title} · <span className="num">Edition {ed.number}</span>
            </strong>
            <RecordLinks code={code} source={`binder:${shownEdition}`} />
            <Tag className="u4-profile-badge" color={ed.binder.record_profile === "private_prep" ? undefined : "blue"}>
              {ed.binder.record_profile_label}
            </Tag>
            <StatusDot frozen={ed.frozen} />
            <span className="muted num">{ed.leaf_count} {ed.leaf_count === 1 ? "leaf" : "leaves"}</span>
            <span className="muted u4-ell">{ed.binder.audience_label}</span>
          </>
        ) : (
          <strong>Leaf map</strong>
        )}
        <span className="u4-grow" />
        {toggle}
      </Toolbar>
      <div className="u4-scroll">
        {!shownEdition ? (
          binders.isPending ? null : (
            <p className="muted u4-empty">
              {binders.data?.length
                ? "None of these binders has an edition yet. Choose Build first edition under a binder on the left."
                : `No binders in ${code} yet. Create one with + in the left panel.`}
            </p>
          )
        ) : edition.isPending ? (
          <Spin style={{ margin: 16 }} />
        ) : edition.isError ? (
          <Alert type="error" banner title="Could not load the edition" description={String(edition.error)} />
        ) : ed ? (
          <>
            <RuleProfileChecklist key={ed.binder.id} binder={ed.binder} />
            <LeafMap
              code={code}
              edition={ed}
              selected={selection?.kind === "leaf" ? selection.id : null}
              onSelect={(id) => {
                setSelection({ kind: "leaf", id });
                open("selection");
              }}
              menuFor={(r) => menus.leaf(ed, r)}
            />
          </>
        ) : null}
      </div>
    </>
  );

  // ---------------------------------------------------------------- right

  const selectionTab =
    selection?.kind === "candidate" ? (
      <div className="u4-pad">
        <CandidateDetails
          code={code}
          candidate={selection.candidate}
          onShowInMap={(c) => {
            update({ edition: String(c.edition_id) });
            setView("map");
            setSelection({ kind: "leaf", id: c.leaf_id });
          }}
        />
      </div>
    ) : leaf && ed ? (
      <div className="u4-pad">
        <LeafDetails code={code} edition={ed} leaf={leaf} onFindElsewhere={runQuery} onRemoved={() => setSelection(null)} />
      </div>
    ) : (
      <p className="muted u4-pad">Choose a leaf in the map, or a lookup result, to see it here.</p>
    );

  const editionTab = ed ? (
    <EditionDetails
      code={code}
      edition={ed}
      binder={shownBinder}
      onEditionCreated={showEdition}
      exportRequested={exportFor === ed.id}
      onExportOpened={exportOpened}
    />
  ) : (
    <p className="muted u4-pad">Choose an edition in the left panel.</p>
  );

  const addTab = (
    <>
      <PanelSection title={ed ? `Map leaves · edition ${ed.number}` : "Map leaves"}>
        {ed && !ed.frozen ? (
          <AddLeavesForm code={code} editionId={ed.id} onAdded={refreshEdition} />
        ) : (
          <p className="muted u4-p">
            {ed
              ? `Edition ${ed.number} is frozen. Create a new edition (Edition tab) to map leaves.`
              : "Choose a draft edition to map its leaves."}
          </p>
        )}
      </PanelSection>
      <PanelSection title="Case label">
        <AliasForm code={code} />
      </PanelSection>
      <PanelSection title="Court exhibit">
        <ExhibitForm code={code} />
      </PanelSection>
      <PanelSection title="New binder">
        <NewBinderForm ref={newBinderTitle} code={code} onCreated={showEdition} />
      </PanelSection>
    </>
  );

  const selectionLabel = selection?.kind === "candidate" ? "Match" : "Leaf";

  return (
    <Workspace
      id="binders"
      reveal={{ right: reveal || undefined }}
      left={{ label: "Binders and lookup", title: `${code} binders`, content: left }}
      right={{
        label: "Binder details",
        activeTab: rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
        tabs: [
          { key: "selection", label: selectionLabel, children: selectionTab },
          { key: "edition", label: "Edition", children: editionTab },
          { key: "add", label: "Add", children: addTab },
        ],
      }}
    >
      {centre}
    </Workspace>
  );
}

/** Binder → editions, two levels. ↑/↓ move between rows. */
function BinderTree({
  rows,
  selected,
  onSelect,
  binderMenu,
  editionMenu,
  onBuildFirst,
  building,
}: {
  rows: BinderRow[];
  selected: number | null;
  onSelect: (id: number) => void;
  binderMenu: (b: BinderRow) => ContextMenuItem[];
  editionMenu: (e: EditionSummary, b: BinderRow) => ContextMenuItem[];
  /** Create edition 1 of a binder that has none. */
  onBuildFirst: (binderId: number) => void;
  /** Binder whose first edition is being built. */
  building: number | null;
}) {
  const [closed, setClosed] = useState<Record<number, boolean>>({});
  const ref = useRef<HTMLUListElement>(null);
  const rowMenu = useContextMenuAt();
  if (!rows.length) return <p className="muted u4-p">No binders yet.</p>;

  function onKey(e: KeyboardEvent<HTMLUListElement>) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const items = Array.from(ref.current?.querySelectorAll<HTMLButtonElement>("button.u4-tree-item") ?? []);
    const at = items.findIndex((b) => b === document.activeElement);
    if (at < 0) return;
    e.preventDefault();
    items[Math.min(items.length - 1, Math.max(0, at + (e.key === "ArrowDown" ? 1 : -1)))].focus();
  }

  return (
    <>
      <ul className="u4-plain u4-tree" ref={ref} onKeyDown={onKey} aria-label="Binders and editions">
        {rows.map((b) => {
          const open = !closed[b.id];
          return (
            <li key={b.id}>
              <button
                type="button"
                className="u4-tree-item u4-tree-binder"
                aria-expanded={open}
                onClick={() => setClosed((c) => ({ ...c, [b.id]: open }))}
                title={b.purpose || undefined}
                {...rowMenu.bind(() => binderMenu(b))}
              >
                {open ? <DownOutlined aria-hidden /> : <RightOutlined aria-hidden />}
                <span className="u4-ell">{b.title}</span>
                {b.audience === "private" && <span className="dot privileged" title="Private work product" aria-label="Private work product" />}
              </button>
              {open && (
                <ul className="u4-plain">
                  {b.editions.map((e) => (
                    <li key={e.id}>
                      <ListRow
                        className="u4-tree-item u4-tree-edition"
                        selected={selected === e.id}
                        title={<span className="num">Edition {e.number}</span>}
                        meta={<span className="num">{e.leaf_count} {e.leaf_count === 1 ? "leaf" : "leaves"}</span>}
                        trailing={<StatusDot frozen={e.frozen} />}
                        onClick={() => onSelect(e.id)}
                        {...rowMenu.bind(() => editionMenu(e, b))}
                      />
                    </li>
                  ))}
                  {b.editions.length === 0 && (
                    <li className="u4-tree-none">
                      <span className="muted">No editions yet</span>
                      <Button
                        size="small"
                        type="link"
                        icon={<PlusOutlined />}
                        loading={building === b.id}
                        onClick={() => onBuildFirst(b.id)}
                        aria-label={`Build first edition of ${b.title}`}
                      >
                        Build first edition
                      </Button>
                    </li>
                  )}
                </ul>
              )}
            </li>
          );
        })}
      </ul>
      {rowMenu.menu}
    </>
  );
}

/** Collapsible rule-profile checklist shown above the leaf map. */
function RuleProfileChecklist({ binder }: { binder: Omit<BinderRow, "editions"> }) {
  const [open, setOpen] = useState(binder.record_profile !== "private_prep");
  const guidance = binder.profile_guidance;
  if (!guidance) return null;

  return (
    <section className="u4-profile-card" aria-label="Rule profile checklist">
      <button
        type="button"
        className="u4-profile-toggle"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        {open ? <DownOutlined aria-hidden /> : <RightOutlined aria-hidden />}
        <span className="u4-profile-title">Rule profile checklist</span>
        <span className="muted">{guidance.rule_ref}</span>
        <span className="u4-grow" />
        <span className="muted num">
          {guidance.required_sections.length} required · {guidance.excluded_items.length} excluded
        </span>
      </button>
      {open && (
        <div className="u4-profile-body">
          <div className="u4-profile-col">
            <div className="u4-profile-h">Required sections</div>
            <ul className="u4-profile-list">
              {guidance.required_sections.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </div>
          <div className="u4-profile-col">
            <div className="u4-profile-h u4-amber">Excluded / not permitted</div>
            <ul className="u4-profile-list">
              {guidance.excluded_items.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}

/** Right (Add tab): a new binder with BC Supreme Court record profile selection; edition 1 is created as a draft. */
const NewBinderForm = forwardRef<InputRef, { code: string; onCreated: (editionId: number) => void }>(
  function NewBinderForm({ code, onCreated }, ref) {
    const qc = useQueryClient();
    const [title, setTitle] = useState("");
    const [purpose, setPurpose] = useState("");
    const [hearing, setHearing] = useState("");
    const [recordProfile, setRecordProfile] = useState<RecordProfile>("private_prep");
    const [audience, setAudience] = useState<"private" | "shareable">("private");
    const create = useMutation({
      mutationFn: () =>
        api<BinderRow>(`proceedings/${code}/binders`, {
          method: "POST",
          body: JSON.stringify({ title, purpose, hearing, audience, record_profile: recordProfile }),
        }),
      onSuccess: (b) => {
        qc.invalidateQueries({ queryKey: ["binders", code] });
        setTitle("");
        setPurpose("");
        setHearing("");
        setRecordProfile("private_prep");
        setAudience("private");
        if (b.editions[0]) onCreated(b.editions[0].id);
      },
    });
    return (
      <form
        className="u4-form"
        aria-label={`New binder in ${code}`}
        onSubmit={(e) => {
          e.preventDefault();
          if (title.trim()) create.mutate();
        }}
      >
        <div className="u4-grid">
          <Field label="Title" htmlFor="nb-title" wide>
            <Input ref={ref} id="nb-title" size="small" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Trial record" />
          </Field>
          <Field label="Record profile" htmlFor="nb-profile" wide>
            <Select
              id="nb-profile"
              size="small"
              value={recordProfile}
              onChange={(value: RecordProfile) => {
                setRecordProfile(value);
                const opt = RECORD_PROFILE_OPTIONS.find((o) => o.value === value);
                if (opt) setAudience(opt.audienceDefault);
              }}
              options={RECORD_PROFILE_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
            />
          </Field>
          <Field label="Purpose" htmlFor="nb-purpose" wide>
            <Input id="nb-purpose" size="small" value={purpose} onChange={(e) => setPurpose(e.target.value)} />
          </Field>
          <Field label="Hearing" htmlFor="nb-hearing" wide>
            <Input id="nb-hearing" size="small" value={hearing} onChange={(e) => setHearing(e.target.value)} />
          </Field>
          <Field label="Audience" htmlFor="nb-audience" wide>
            <Select
              id="nb-audience"
              size="small"
              value={audience}
              onChange={setAudience}
              options={[
                { value: "private", label: "Private work product" },
                { value: "shareable", label: "Shareable with the court and parties" },
              ]}
            />
          </Field>
        </div>
        <p className="muted u4-help">Edition 1 is created as a draft. Map its leaves, then freeze it.</p>
        {create.isError && <Alert type="error" showIcon title={(create.error as Error).message} />}
        <div>
          <Button size="small" htmlType="submit" loading={create.isPending} disabled={!title.trim()}>
            Create binder
          </Button>
        </div>
      </form>
    );
  },
);
