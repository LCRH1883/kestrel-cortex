import { RecordLinks } from "../links/RecordLinks";
import { ExportOutlined, LinkOutlined, SearchOutlined } from "@ant-design/icons";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Checkbox, Input, Pagination, Radio, Result, Spin } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { binderLocationUrl, binderLookupUrl, claimUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { ListRow, PanelSection, Prop, PropertyList, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { MeaningIndexPanel } from "./MeaningIndexPanel";
import {
  getBlockText,
  runSearch,
  type BinderChip,
  type ResultKind,
  type SearchMode,
  type SearchResponse,
  type SearchResult,
} from "./searchApi";
import "./search.css";

const MODES: { key: SearchMode; label: string; hint: string }[] = [
  { key: "auto", label: "All", hint: "Labels and IDs first, then a quoted phrase or keywords." },
  { key: "exact", label: "Exact", hint: "Evidence labels, case labels, binder locations, claim IDs, paragraph and file numbers." },
  { key: "literal", label: "Literal", hint: "Only passages that contain these exact words in this order." },
  { key: "text", label: "Text", hint: "Keyword search of source text, OCR, notes, claims and pleadings." },
  { key: "fuzzy", label: "Similar spelling", hint: "Find spelling variants in permitted source text and names." },
  { key: "semantic", label: "Meaning", hint: "Find related passages using a local model and the proceeding's index." },
  { key: "hybrid", label: "Combined", hint: "Merge keyword and meaning results, keeping exact references first." },
];

const KIND_LABEL: Record<string, string> = {
  evidence_passage: "Passages in sources",
  evidence_item: "Evidence",
  binder_location: "Binder locations",
  claim: "Claims",
  pleading_paragraph: "Pleading paragraphs",
  draft: "Notes and drafts",
  proceeding: "Proceeding",
  authority: "Authorities",
  argument: "Arguments",
  proposition: "Propositions",
  incident: "Incidents",
  inference: "Reasoning steps",
  analysis_term: "Search terms",
  chronology: "Chronology",
  correspondence: "Correspondence",
  approved_snippet: "Approved snippets",
  chat_transcript: "Voice-note transcripts",
  task: "Tasks",
};

function kindLabel(kind: ResultKind): string {
  return KIND_LABEL[kind] ?? kind.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}

const SOURCE_STATE_HINT: Record<string, string> = {
  "source-linked": "Every quotation in this note is still word-for-word from its source.",
  "source-linked, edited": "A quotation in this note was changed; it no longer matches the source word-for-word.",
};

const MATCH_LABEL: Record<string, string> = {
  exact_label: "exact label",
  literal: "literal",
  keyword: "keyword",
  substring: "substring",
  operator: "header operator",
  filter: "filter",
  similar_spelling: "similar spelling",
  meaning: "meaning",
};

/** Operator fields the search API adds (search.operators); optional so older responses still type-check. */
type OperatorFields = { notice?: string | null; ignored_operators?: string[] };

/** Search: mode, kinds and options (left) · hits with snippets (centre) · preview of the selected hit (right). */
export function SearchPage() {
  const { code = "" } = useParams();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const mode = (MODES.some((m) => m.key === params.get("mode")) ? params.get("mode") : "auto") as SearchMode;
  const meaningMode = mode === "semantic" || mode === "hybrid";
  const optionalMode = meaningMode || mode === "fuzzy";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const includeNotes = params.get("notes") !== "0";
  const kindsParam = params.get("kinds") ?? "";
  const kinds = useMemo(() => kindsParam.split(",").filter(Boolean), [kindsParam]);

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);

  // The header box (⌘K) writes ?q=; this box follows it.
  const [input, setInput] = useState(q);
  useEffect(() => setInput(q), [q]);

  const search = useQuery({
    queryKey: ["search", code, q, mode, page, includeNotes, kindsParam],
    queryFn: () => runSearch(code, q, mode, page, includeNotes, kinds),
    enabled: !!proceeding && q.trim() !== "",
    placeholderData: optionalMode ? undefined : keepPreviousData,
    staleTime: 0,
  });
  // Per-kind counts for the filter list: with a kind filter on, ask once more without it (same key as the
  // unfiltered first page, so it is usually cached already).
  const unfiltered = useQuery({
    queryKey: ["search", code, q, mode, 1, includeNotes, ""],
    queryFn: () => runSearch(code, q, mode, 1, includeNotes),
    enabled: !!proceeding && q.trim() !== "" && kinds.length > 0 && !optionalMode,
    placeholderData: keepPreviousData,
  });
  const loading = search.isPending || (optionalMode && search.isFetching);
  const counts = (kinds.length && !optionalMode ? unfiltered.data?.counts : search.data?.counts) ?? {};
  const results = useMemo(() => loading ? [] : search.data?.results ?? [], [loading, search.data]);
  const [active, setActive] = useState(0);
  const [reveal, setReveal] = useState(0);
  const listRef = useRef<HTMLDivElement>(null);
  useEffect(() => setActive(0), [search.data]);
  const selected = results[active];
  const { message } = AntApp.useApp();
  const { bind, menu } = useContextMenuAt();
  /** A result's context menu: open (as the preview's button), open in a new tab, copy link. */
  const hitMenu = (r: SearchResult): ContextMenuItem[] => [
    { key: "open", label: openLabel(r), icon: <ExportOutlined />, onSelect: () => navigate(r.url) },
    { key: "tab", label: "Open in new tab", icon: <ExportOutlined />, onSelect: () => window.open(r.url, "_blank", "noopener") },
    { type: "divider" },
    {
      key: "link",
      label: "Copy link",
      icon: <LinkOutlined />,
      onSelect: () =>
        navigator.clipboard.writeText(window.location.origin + r.url).then(
          () => message.success("Link copied"),
          () => message.error("Could not copy the link"),
        ),
    },
  ];

  function update(next: Partial<{ q: string; mode: SearchMode; page: number; notes: boolean; kinds: string[] }>) {
    const p = new URLSearchParams(params);
    if (next.q !== undefined) p.set("q", next.q);
    if (next.mode !== undefined) p.set("mode", next.mode);
    if (next.notes !== undefined) {
      if (next.notes) p.delete("notes");
      else p.set("notes", "0");
    }
    if (next.kinds !== undefined) {
      if (next.kinds.length) p.set("kinds", next.kinds.join(","));
      else p.delete("kinds");
    }
    if (next.page !== undefined && next.page > 1) p.set("page", String(next.page));
    else p.delete("page");
    setParams(p);
  }

  function focusRow(i: number) {
    listRef.current?.querySelector<HTMLElement>(`[data-hit="${i}"]`)?.focus();
  }

  function move(delta: number) {
    if (!results.length) return;
    const next = Math.min(results.length - 1, Math.max(0, active + delta));
    setActive(next);
    focusRow(next);
  }

  function onListKey(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      move(1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (active === 0) document.getElementById("search-page-input")?.focus();
      else move(-1);
    }
  }

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  const groups = groupByKind(results);
  let flatIndex = -1;
  const knownKinds = Array.from(new Set([
    ...Object.keys(KIND_LABEL), ...(mode === "fuzzy" ? ["person"] : []), ...Object.keys(counts), ...kinds,
  ]));

  return (
    <Workspace
      id="search"
      reveal={{ right: reveal || undefined }}
      left={{
        label: "Search filters",
        title: "Search",
        content: (
          <>
            <PanelSection title="Mode">
              <Radio.Group
                className="srch-modes"
                value={mode}
                onChange={(e) => update({ mode: e.target.value as SearchMode, page: 1 })}
                aria-label="Search mode"
              >
                {MODES.map((m) => (
                  <Radio key={m.key} value={m.key}>
                    {m.label}
                  </Radio>
                ))}
              </Radio.Group>
              <p className="muted srch-hint">{MODES.find((m) => m.key === mode)?.hint}</p>
            </PanelSection>
            {meaningMode && proceeding && <MeaningIndexPanel key={code} code={code} />}
            <PanelSection
              title="Kinds"
              extra={
                kinds.length ? (
                  <Button
                    type="link"
                    size="small"
                    aria-label="Search all kinds"
                    onClick={() => update({ kinds: [], page: 1 })}
                  >
                    All
                  </Button>
                ) : undefined
              }
            >
              <div className="srch-kinds" role="group" aria-label="Limit to kinds">
                {knownKinds.map((k) => (
                  <Checkbox
                    key={k}
                    checked={kinds.includes(k)}
                    onChange={(e) =>
                      update({ kinds: e.target.checked ? [...kinds, k] : kinds.filter((x) => x !== k), page: 1 })
                    }
                  >
                    <span className="srch-kind">
                      <span>{kindLabel(k)}</span>
                      {q.trim() && <span className="muted num">{counts[k] ?? 0}</span>}
                    </span>
                  </Checkbox>
                ))}
              </div>
              {!kinds.length && <p className="muted srch-hint">All kinds are searched. Tick some to narrow.</p>}
            </PanelSection>
            <PanelSection title="Options">
              <Checkbox checked={includeNotes} onChange={(e) => update({ notes: e.target.checked, page: 1 })}>
                Include private notes
              </Checkbox>
            </PanelSection>
          </>
        ),
      }}
      right={{
        label: "Preview",
        title: "Preview",
        content: selected ? (
          <Preview code={code} r={selected} />
        ) : (
          <p className="muted srch-pad">Select a result to preview it.</p>
        ),
      }}
    >
      <Toolbar>
        <Input
          id="search-page-input"
          className="srch-input"
          allowClear
          prefix={<SearchOutlined aria-hidden />}
          aria-label={`Search ${code}`}
          placeholder={`Search ${code}: a phrase, exact quote, evidence label, claim or binder location`}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown" && results.length) {
              e.preventDefault();
              setActive(0);
              focusRow(0);
            } else if (e.key === "Enter") {
              e.preventDefault();
              const text = input.trim();
              if (text === q.trim() && results[active]) navigate(results[active].url);
              else if (text) update({ q: text, page: 1 });
            }
          }}
        />
        {search.data && !loading && q.trim() && <Summary data={search.data} code={code} />}
      </Toolbar>

      <div className="srch-scroll" ref={listRef} onKeyDown={onListKey}>
        {menu}
        {!q.trim() ? (
          <>
            <p className="muted srch-pad">Type in the box to search {code}. Results stay within this proceeding.</p>
            <p className="muted srch-pad srch-hint">
              Filters you can add: <span className="mono">claim:A1</span>, <span className="mono">incident:INC-1</span>,{" "}
              <span className="mono">event:12</span>, <span className="mono">has:gap</span>,{" "}
              <span className="mono">review:proposed</span>, <span className="mono">review:reviewed</span>,{" "}
              <span className="mono">kind:event</span>. A filter on its own lists every match.
            </p>
          </>
        ) : loading ? (
          <Spin style={{ display: "block", margin: 32 }} />
        ) : search.isError ? (
          <Alert style={{ margin: 16 }} type="error" showIcon title="Search failed" description={search.error.message} />
        ) : (
          <>
            <Notices data={search.data} code={code} />
            {meaningMode && (
              <Button type="link" size="small" onClick={() => update({ mode: "text", page: 1 })}>
                Use keyword search
              </Button>
            )}
            {search.data.total === 0 ? (
              <p className="srch-pad">
                No results in {code} for “{q}”
                {kinds.length ? " in the ticked kinds" : ""}
                {mode === "literal" || mode === "exact" ? (
                  <>
                    . Try{" "}
                    <Button type="link" size="small" className="srch-inline" onClick={() => update({ mode: "auto", page: 1 })}>
                      All
                    </Button>{" "}
                    or{" "}
                    <Button type="link" size="small" className="srch-inline" onClick={() => update({ mode: "text", page: 1 })}>
                      Text
                    </Button>
                    .
                  </>
                ) : (
                  "."
                )}
              </p>
            ) : (
              <>
                {groups.map(([kind, rows]) => (
                  <section key={kind} aria-label={kindLabel(kind)} className="srch-group">
                    <h2 className="srch-group-title">
                      {kindLabel(kind)} <span className="num">{search.data.counts[kind] ?? rows.length}</span>
                    </h2>
                    {rows.map((r) => {
                      flatIndex += 1;
                      const i = flatIndex;
                      return (
                        <Hit
                          key={r.key}
                          code={code}
                          r={r}
                          index={i}
                          active={i === active}
                          onSelect={() => {
                            setActive(i);
                            setReveal((n) => n + 1);
                          }}
                          onFocus={() => setActive(i)}
                          onOpen={() => navigate(r.url)}
                          menu={bind(() => hitMenu(r))}
                        />
                      );
                    })}
                  </section>
                ))}
                {search.data.total > search.data.limit && (
                  <Pagination
                    className="srch-pager"
                    size="small"
                    current={page}
                    pageSize={search.data.limit}
                    total={search.data.total}
                    showSizeChanger={false}
                    onChange={(p) => update({ page: p })}
                  />
                )}
              </>
            )}
          </>
        )}
      </div>
    </Workspace>
  );
}

function groupByKind(results: SearchResult[]): [ResultKind, SearchResult[]][] {
  const order: ResultKind[] = [];
  const map = new Map<ResultKind, SearchResult[]>();
  for (const r of results) {
    if (!map.has(r.kind)) {
      map.set(r.kind, []);
      order.push(r.kind);
    }
    map.get(r.kind)!.push(r);
  }
  return order.map((k) => [k, map.get(k)!]);
}

function Summary({ data, code }: { data: SearchResponse; code: string }) {
  return (
    <span className="muted num srch-summary">
      {data.total}
      {data.capped ? "+" : ""} result{data.total === 1 ? "" : "s"} in {code}
      {data.effective_modes.length > 0 && ` · ${data.effective_modes.join(" + ")}`}
      {" · ↑↓ move, Enter opens"}
    </span>
  );
}

/** Resolver note, provider failures and coverage gaps, as single lines above the hits. */
function Notices({ data, code }: { data: SearchResponse; code: string }) {
  const c = data.coverage;
  const errors = data.provider_errors ?? [];
  const notice = (data as SearchResponse & OperatorFields).notice;
  if (!notice && !errors.length && !data.resolver?.message && !c.processing && !c.failed && !c.not_searchable) {
    return null;
  }
  return (
    <div className="srch-notices">
      {notice && <div role="status">{notice}</div>}
      {errors.length > 0 && (
        <Alert
          type="warning"
          showIcon
          title={`Some record types could not be searched just now: ${errors.map(kindLabel).join(", ")}`}
        />
      )}
      {data.resolver?.message && (
        <div>
          {data.resolver.message}
          {data.resolver.interpretation && (
            <span className="muted"> Numbers here are read as: {data.resolver.interpretation}.</span>
          )}
        </div>
      )}
      {c.processing > 0 && (
        <div title={c.processing_labels.join(", ")}>
          <span className="dot warn" /> {c.processing} file{c.processing === 1 ? " is" : "s are"} still being processed and
          not yet searchable: <EvidenceLabels code={code} labels={c.processing_labels} />
        </div>
      )}
      {c.failed > 0 && (
        <div>
          <span className="dot error" /> {c.failed} file{c.failed === 1 ? "" : "s"} could not be read, so{" "}
          {c.failed === 1 ? "its" : "their"} text is not searched: <EvidenceLabels code={code} labels={c.failed_labels} />
          {" · "}
          <Link to={`/c/${code}/evidence`}>Open evidence to retry</Link>
        </div>
      )}
      {c.not_searchable > 0 && (
        <div className="muted">
          {c.not_searchable} file{c.not_searchable === 1 ? "" : "s"} in a format whose text isn't extracted yet
          {c.not_searchable === 1 ? " is" : " are"} matched by label and title only.
        </div>
      )}
    </div>
  );
}

/** Evidence labels, each a link to its details, separated by ", ". */
function EvidenceLabels({ code, labels }: { code: string; labels: string[] }) {
  return (
    <span className="mono">
      {labels.map((l, i) => (
        <span key={`${l}-${i}`}>
          {i > 0 && ", "}
          <RefLink to={evidenceUrl(code, l)} title="Open the evidence details">
            {l}
          </RefLink>
        </span>
      ))}
    </span>
  );
}

function Hit({
  code,
  r,
  index,
  active,
  onSelect,
  onFocus,
  onOpen,
  menu,
}: {
  code: string;
  r: SearchResult;
  index: number;
  active: boolean;
  onSelect: () => void;
  onFocus: () => void;
  onOpen: () => void;
  /** Right-click / Shift+F10 handlers from useContextMenuAt. */
  menu: ReturnType<ReturnType<typeof useContextMenuAt>["bind"]>;
}) {
  const { title, meta } = heading(r, code);
  return (
    <ListRow
      withLinks={r.kind === "pleading_paragraph" && !!r.claim_local_id}
      className="srch-hit"
      data-hit={index}
      selected={active}
      tabIndex={active ? 0 : -1}
      onClick={onSelect}
      onDoubleClick={onOpen}
      onFocus={onFocus}
      onContextMenu={menu.onContextMenu}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          onOpen();
        } else menu.onKeyDown(e);
      }}
      title={title}
      meta={meta}
      trailing={
        r.match.length ? <span className="srch-match">{r.match.map((m) => MATCH_LABEL[m] ?? m).join(", ")}</span> : undefined
      }
      secondary={
        r.excerpt ? (
          <span className={isQuote(r) ? "srch-snippet quote-like" : "srch-snippet"}>
            <Highlighted text={r.excerpt} ranges={r.highlights} />
          </span>
        ) : undefined
      }
    />
  );
}

function isQuote(r: SearchResult) {
  return r.kind === "evidence_passage" || r.kind === "pleading_paragraph";
}

function page(r: SearchResult) {
  if (r.locator?.kind === "sheet_row") return r.locator.label ?? null;
  return r.page != null ? `p. ${r.page}` : null;
}

/**
 * First line of a hit: label and title, then a grey locator. Plain text, no chips.
 * With `code`, a pleading paragraph's claim in the meta is a link (its row must use `withLinks`).
 */
function heading(r: SearchResult, code?: string): { title: React.ReactNode; meta?: React.ReactNode } {
  const label = (l?: string | null) => (l ? <span className="mono srch-label">{l}</span> : null);
  switch (r.kind) {
    case "evidence_passage":
      return {
        title: (
          <>
            {label(r.label)}
            {r.title}
          </>
        ),
        meta: <span className="num">{[`v${r.version}`, page(r), r.origin_label].filter(Boolean).join(" · ")}</span>,
      };
    case "evidence_item":
      return {
        title: (
          <>
            {label(r.label)}
            {r.title}
          </>
        ),
        meta: page(r) && <span className="num">{page(r)}</span>,
      };
    case "binder_location":
      return {
        title: (
          <>
            {label(r.label)}
            {r.label ? r.interpretation && <span className="muted">matched as {r.interpretation}</span> : r.title}
          </>
        ),
        meta: r.version != null && <span className="num">{[`v${r.version}`, page(r)].filter(Boolean).join(" · ")}</span>,
      };
    case "claim":
      return {
        title: (
          <>
            {label(r.local_id)}
            {r.title}
          </>
        ),
        meta: r.pleaded_at,
      };
    case "pleading_paragraph":
      return {
        title: (
          <>
            {label(r.label)}
            {r.doc_type}
          </>
        ),
        meta:
          code && r.claim_local_id ? (
            <>
              {r.is_current === false ? "superseded · " : ""}
              claim{" "}
              <RefLink to={claimUrl(code, r.claim_local_id)} title="Open the claim">
                {r.claim_local_id}
              </RefLink>
            </>
          ) : (
            [r.is_current === false ? "superseded" : null, r.claim_local_id ? `claim ${r.claim_local_id}` : null]
              .filter(Boolean)
              .join(" · ")
          ),
      };
    case "draft":
      return {
        title: (
          <>
            {label(r.label ?? "Note")}
            {r.title}
          </>
        ),
        meta: (
          <span className="num" title={r.source_state ? SOURCE_STATE_HINT[r.source_state] : undefined}>
            {r.format === "docx" ? "Word · " : ""}rev {r.head_revision} · private
            {r.source_state === "source-linked, edited" && (
              <>
                {" · "}
                <span className="dot warn" /> quote edited
              </>
            )}
          </span>
        ),
      };
    default:
      return {
        title: (
          <>
            {label(r.label)}
            {r.title}
          </>
        ),
      };
  }
}

function openLabel(r: SearchResult) {
  if (r.url.includes("/read/")) return "Open in reader";
  if (r.kind === "draft") return "Open note";
  if (r.kind === "claim" || r.kind === "pleading_paragraph") return "Open claim";
  return "Open";
}

/** Right panel: the selected hit's passage, locator and an open action. */
function resultSource(r: SearchResult, code: string) {
  const url = new URL(r.url, "https://local.invalid");
  if (!url.pathname.startsWith(`/c/${code}/`)) return;
  if (r.kind === "claim" && r.local_id) return `claim:${r.local_id}`;
  if (r.kind === "draft" && r.id) return `draft:${r.id}`;
  if (r.label && ["evidence_item", "evidence_passage", "binder_location"].includes(r.kind)) {
    return `evidence:${r.label}`;
  }
  const [, , , page, key] = url.pathname.split("/");
  if (page === "chats" && key && !["compare", "timeline"].includes(key)) return `chat:${decodeURIComponent(key)}`;
  if (page === "correspondence" && key) return key.startsWith("letter-") ? `letter:${key.slice(7)}` : `mail:${decodeURIComponent(key)}`;
  if (page === "documents" && key) return `document:${key}`;
  if (page === "applications" && key) return `application:${key}`;
  const params = url.searchParams;
  for (const [path, param, kind] of [
    ["chronology", "event", "event"], ["people", "person", "person"], ["tasks", "id", "task"],
    ["authorities", "arg", "argument"], ["authorities", "id", "authority"], ["binders", "edition", "binder"],
    ["analysis", "proposition", "proposition"], ["legislation", "section", "section"],
  ]) if (page === path && params.has(param)) return `${kind}:${params.get(param)}`;
}

function Preview({ code, r }: { code: string; r: SearchResult }) {
  const navigate = useNavigate();
  const blockId = r.kind === "evidence_passage" ? r.locator?.block_id : undefined;
  const fullBlock = useQuery({
    queryKey: ["blockText", code, blockId],
    queryFn: () => getBlockText(code, blockId!),
    enabled: blockId != null,
    staleTime: 60_000,
  });
  const { title } = heading(r);
  const source = resultSource(r, code);
  const locator = [
    r.version != null ? `version ${r.version}` : null,
    r.locator?.kind === "sheet_row" ? r.locator.label : r.page != null ? `PDF page ${r.page}` : null,
    r.origin_label || null,
  ].filter(Boolean);
  const fullText = fullBlock.data?.text;
  const fullRanges: [number, number][] =
    fullText && r.locator?.start != null && r.locator?.end != null && r.locator.end > r.locator.start
      ? [[r.locator.start, r.locator.end]]
      : [];
  return (
    <div className="srch-preview">
      <div className="srch-preview-title">{title} {source && <RecordLinks code={code} source={source} />}</div>
      <div>
        <Button type="primary" size="small" onClick={() => navigate(r.url)}>
          {openLabel(r)}
        </Button>
      </div>
      {(fullText || r.excerpt) && (
        <div className={isQuote(r) ? "quote srch-quote" : "srch-plain"}>
          {fullText ? (
            <Highlighted text={fullText} ranges={fullRanges} />
          ) : (
            <Highlighted text={r.excerpt} ranges={r.highlights} />
          )}
        </div>
      )}
      <PropertyList labelWidth={88}>
        <Prop label="Kind">{kindLabel(r.kind)}</Prop>
        {locator.length > 0 && (
          <Prop label="Locator">
            <span className="num">{locator.join(" · ")}</span>
          </Prop>
        )}
        {r.kind === "evidence_passage" && (
          <Prop label="Binder">
            {r.binder_locations?.length ? (
              r.binder_locations.map((b, i) => (
                <div key={i} className="num">
                  <RefLink
                    to={binderLocationUrl(code, { edition: b.edition, volume: b.volume, tab: b.tab, leaf: b.leaf })}
                    title="Open this binder location"
                  >
                    {binderText(b)}
                  </RefLink>
                  {!b.passage && <span className="muted"> · page only</span>}
                </div>
              ))
            ) : (
              <span className="muted">No binder placement</span>
            )}
          </Prop>
        )}
        {(r.aliases ?? []).length > 0 && (
          <Prop label="Case labels">
            <span className="mono">
              {r.aliases!.map((a, i) => (
                <span key={`${a}-${i}`}>
                  {i > 0 && ", "}
                  <RefLink to={binderLookupUrl(code, a)} title="Look up this case label in the binders">
                    {a}
                  </RefLink>
                </span>
              ))}
            </span>
          </Prop>
        )}
        {r.interpretation && <Prop label="Matched as">{r.interpretation}</Prop>}
        {r.pleaded_at && <Prop label="Pleaded at">{r.pleaded_at}</Prop>}
        {r.claim_local_id && (
          <Prop label="Claim">
            <RefLink to={claimUrl(code, r.claim_local_id)} title="Open the claim">
              <span className="mono">{r.claim_local_id}</span>
            </RefLink>
          </Prop>
        )}
        {r.is_current === false && <Prop label="Status">Superseded</Prop>}
        {r.kind === "draft" && (
          <Prop label="Sources">
            {r.source_state ? (
              <span title={SOURCE_STATE_HINT[r.source_state]}>
                <span className={`dot ${r.source_state === "source-linked" ? "ok" : "warn"}`} />{" "}
                {r.source_state === "source-linked" ? "source-linked, verbatim" : "source-linked, edited"}
                {r.link_count ? ` · ${r.link_count} link${r.link_count === 1 ? "" : "s"}` : ""}
              </span>
            ) : (
              <span className="muted">own text</span>
            )}
          </Prop>
        )}
        <Prop label="Match">{r.match.map((m) => MATCH_LABEL[m] ?? m).join(", ") || null}</Prop>
      </PropertyList>
    </div>
  );
}

function binderText(b: BinderChip): string {
  const parts = [
    b.edition != null ? `Ed ${b.edition}` : null,
    b.volume != null ? `Vol ${b.volume}` : null,
    b.tab ? `Tab ${b.tab}` : null,
    b.leaf != null ? `Leaf ${b.leaf}` : null,
  ].filter(Boolean);
  const printed = b.printed_label ? ` (printed ${b.printed_label})` : "";
  return `${b.binder ? `${b.binder}: ` : ""}${parts.join(" · ")}${printed}`;
}

/** Highlight ranges are code-point offsets from the server. */
export function Highlighted({ text, ranges }: { text: string; ranges: [number, number][] }) {
  const chars = Array.from(text);
  const sorted = [...(ranges ?? [])].sort((a, b) => a[0] - b[0]);
  const out: React.ReactNode[] = [];
  let pos = 0;
  sorted.forEach(([s, e], i) => {
    if (s < pos || e <= s) return;
    if (s > pos) out.push(chars.slice(pos, s).join(""));
    out.push(<mark key={i}>{chars.slice(s, e).join("")}</mark>);
    pos = e;
  });
  if (pos < chars.length) out.push(chars.slice(pos).join(""));
  return <>{out}</>;
}
