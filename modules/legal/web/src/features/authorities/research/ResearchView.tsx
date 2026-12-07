import { ArrowLeftOutlined, CheckCircleOutlined, ExportOutlined, InfoCircleOutlined, RobotOutlined, SearchOutlined } from "@ant-design/icons";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient, type InfiniteData } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Popconfirm, Segmented, Select, Skeleton, Switch } from "antd";
import { useEffect, useMemo, useState, type FormEvent, type KeyboardEvent, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { authorityUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { LIST_ROW_SELECTOR, ListRow, PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import { useMenuKit } from "../../claims/menuKit";
import { hitItems } from "./researchMenus";
import { canliiSearchUrl } from "../canlii";
import "./research.css";
import {
  getCoverage,
  getSettings,
  isDisabled,
  readDocument,
  researchError,
  saveDecision,
  searchCaseLaw,
  setAiResearch,
  setEnabled,
  type ExistingRef,
  type ResearchDocument,
  type ResearchHit,
  type ResearchSearchResponse,
  type SaveResponse,
  type SearchParams,
  type SearchType,
  type SnippetSegment,
  type SortOrder,
} from "./types";

/*
 * "Find case law" (Arguments & law, ?view=research). View state lives in the URL so Back/Forward work:
 *   rq  query   st  full_text|name   ds  courts (comma list)   from / to  dates   sort
 *   sel  the selected result (citation)   doc  the decision open in the reader (citation)
 *
 * Every request to A2AJ is one the user asked for: one search per submit, one read per opened decision
 * (plus "Load more"), one save. Nothing is prefetched or refetched in the background.
 */

type Update = (next: Record<string, string | undefined>, replace?: boolean) => void;

// "pf", "prop", "ptext" belong to "AI suggestions" (?view=proposals, see Proposals.tsx) and the "t…" keys to the
// treatment list (?view=treatment, see Treatment.tsx); they are cleared with the rest.
const RESEARCH_KEYS = ["rq", "st", "ds", "from", "to", "sort", "sel", "doc", "pf", "prop", "ptext", "tf", "tc", "ty", "tp", "tsel", "tdoc"];

/** No automatic refetches: each outbound request must come from a user action. */
const ONCE = {
  staleTime: Infinity,
  gcTime: 30 * 60 * 1000,
  refetchOnWindowFocus: false,
  refetchOnReconnect: false,
  refetchOnMount: false,
  retry: false,
} as const;

const PRIVACY = "Only the words you type and citations are sent to A2AJ; nothing from your case files.";
const GAP = "Not covered: Ontario Superior Court, Alberta, Quebec";
const AI_LIMITS =
  "AI searches are limited to 200 characters, refuse party names, evidence labels and contact details, and are logged.";

export function isResearchView(params: URLSearchParams) {
  return params.get("view") === "research";
}

/** Clears every research parameter (used when leaving the research view). */
export function leaveResearch(): Record<string, undefined> {
  return Object.fromEntries([["view", undefined], ...RESEARCH_KEYS.map((k) => [k, undefined])]);
}

function readSearch(params: URLSearchParams): SearchParams {
  const st = params.get("st") === "name" ? "name" : "full_text";
  const sort = params.get("sort");
  return {
    q: params.get("rq") ?? "",
    search_type: st,
    datasets: (params.get("ds") ?? "").split(",").filter(Boolean),
    start_date: params.get("from") ?? "",
    end_date: params.get("to") ?? "",
    sort: sort === "newest_first" || sort === "oldest_first" ? sort : "default",
  };
}

export function useSettings() {
  return useQuery({ queryKey: ["research-settings"], queryFn: getSettings, staleTime: 60_000, retry: false });
}

function useSearch(code: string, p: SearchParams, enabled: boolean) {
  return useQuery({
    queryKey: ["research-search", code, p],
    queryFn: () => searchCaseLaw(code, p),
    enabled: enabled && !!p.q.trim(),
    ...ONCE,
  });
}

function useDocument(code: string, citation: string, enabled: boolean) {
  return useInfiniteQuery({
    queryKey: ["research-doc", code, citation],
    queryFn: ({ pageParam }) => readDocument(code, citation, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last: ResearchDocument) => (last.has_more ? last.end : undefined),
    enabled: enabled && !!citation,
    ...ONCE,
  });
}

/** Search snippet: hits as <mark> + bold. Plain React text nodes only (the server already stripped markup). */
function Snippet({ segments }: { segments: SnippetSegment[] }) {
  return (
    <>
      {segments.map((s, i) =>
        s.hit ? (
          <mark key={i} className="rs-hit">
            <b>{s.text}</b>
          </mark>
        ) : (
          <span key={i}>{s.text}</span>
        ),
      )}
    </>
  );
}

function SavedLink({ code, existing }: { code: string; existing: ExistingRef }) {
  return (
    <RefLink to={authorityUrl(code, existing.id)} title={`Saved as ${existing.citation} — open the authority`} className="rs-saved">
      <CheckCircleOutlined aria-hidden /> Saved
    </RefLink>
  );
}

function ExternalLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" title={href} className="rs-ext">
      <ExportOutlined aria-hidden /> {children}
    </a>
  );
}

/** ↑/↓ move focus through the result rows; Enter opens one (opening replaces the list, so arrows don't). */
function focusNav(e: KeyboardEvent<HTMLElement>) {
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const rows = Array.from(e.currentTarget.querySelectorAll<HTMLElement>(LIST_ROW_SELECTOR));
  if (!rows.length) return;
  e.preventDefault();
  const at = rows.indexOf(document.activeElement as HTMLElement);
  rows[Math.max(0, Math.min(rows.length - 1, at < 0 ? 0 : at + (e.key === "ArrowDown" ? 1 : -1)))].focus();
}

// ---------------------------------------------------------------- off

function ResearchOff({ onTurnOn, pending, error }: { onTurnOn: () => void; pending: boolean; error?: string }) {
  const settings = useSettings();
  const provider = settings.data?.provider;
  return (
    <div className="rs-off">
      <h2 className="rs-off-title">Case-law search is off</h2>
      <p>
        Find case law searches and reads Canadian court decisions through{" "}
        {provider ? (
          <a href={provider.site} target="_blank" rel="noopener noreferrer">
            {provider.name}
          </a>
        ) : (
          "A2AJ (Access to Algorithmic Justice, York University)"
        )}
        , a free public service. You can save a decision to your authorities, with notes and an imported copy.
      </p>
      <p className="rs-off-note">
        <InfoCircleOutlined aria-hidden /> <b>Privacy.</b> {PRIVACY} Every request is logged in this app.
      </p>
      <p>
        <b>Coverage.</b> {provider?.coverage_note || `${GAP}. Use “Search CanLII” on the left for those courts.`}
      </p>
      <p className="muted">The rest of the app works offline whether this is on or off.</p>
      {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 12 }} />}
      <Button type="primary" loading={pending} onClick={onTurnOn}>
        Turn on case-law search
      </Button>
    </div>
  );
}

// ---------------------------------------------------------------- centre

export function ResearchCentre({ code, params, update }: { code: string; params: URLSearchParams; update: Update }) {
  const qc = useQueryClient();
  const settings = useSettings();
  const enabled = !!settings.data?.a2aj_enabled;
  const p = useMemo(() => readSearch(params), [params]);
  const doc = params.get("doc") ?? "";
  const sel = params.get("sel") ?? "";
  const search = useSearch(code, p, enabled);
  const reader = useDocument(code, doc, enabled);

  const toggle = useMutation({
    mutationFn: setEnabled,
    onSuccess: (s) => {
      qc.setQueryData(["research-settings"], s);
      // Forget results and "turned off" refusals; when turned on, the search on screen (if any) runs once.
      qc.resetQueries({ queryKey: ["research-search"] });
      qc.resetQueries({ queryKey: ["research-doc"] });
    },
  });

  // The server says it's off (e.g. turned off elsewhere): show the explanation.
  const refusedOff = isDisabled(search.error) || isDisabled(reader.error);
  useEffect(() => {
    if (refusedOff) qc.invalidateQueries({ queryKey: ["research-settings"] });
  }, [refusedOff, qc]);

  const off = settings.data ? !settings.data.a2aj_enabled : false;

  const header = (
    <Toolbar>
      {doc ? (
        <>
          <Link to={`?${withoutDoc(params)}`} className="rs-back">
            <ArrowLeftOutlined aria-hidden /> Results
          </Link>
          <h1 className="au-title rs-title" title={reader.data?.pages[0]?.name ?? doc}>
            <i>{reader.data?.pages[0]?.name ?? doc}</i>
          </h1>
          <span className="u5-tb-fill" />
        </>
      ) : (
        <>
          <h1 className="au-title">Find case law</h1>
          <span className="muted u5-tb-fill">Canadian decisions via A2AJ · unofficial copies</span>
        </>
      )}
      {enabled && (
        <Popconfirm
          title="Turn off case-law search?"
          description="Searches stop reaching A2AJ. Saved authorities stay."
          okText="Turn off"
          placement="bottomRight"
          onConfirm={() => toggle.mutate(false)}
        >
          <Button type="link" size="small" className="rs-off-link">
            Turn off
          </Button>
        </Popconfirm>
      )}
    </Toolbar>
  );

  let body: ReactNode;
  if (settings.isPending) {
    body = (
      <div style={{ padding: 16 }}>
        <Skeleton active />
      </div>
    );
  } else if (settings.isError) {
    body = (
      <div style={{ padding: 16 }}>
        <Alert type="error" showIcon title="Could not load the case-law search settings" description={settings.error.message} />
      </div>
    );
  } else if (off || refusedOff) {
    body = (
      <ResearchOff
        onTurnOn={() => toggle.mutate(true)}
        pending={toggle.isPending}
        error={toggle.isError ? toggle.error.message : undefined}
      />
    );
  } else {
    body = (
      <>
        {doc && <Reader code={code} citation={doc} reader={reader} />}
        {/* Kept mounted while reading so the list keeps its scroll position. */}
        <div hidden={!!doc} className="rs-results-wrap">
          <SearchForm key={RESEARCH_KEYS.slice(0, 6).map((k) => params.get(k) ?? "").join("|")} initial={p} update={update} />
          <Results code={code} p={p} search={search} sel={sel} update={update} />
        </div>
      </>
    );
  }

  return (
    <>
      {header}
      {settings.data && <AiResearchSwitch />}
      <div className="au-scroll">{body}</div>
    </>
  );
}

/**
 * Second switch, under the case-law on/off: may AI agents search and read case law too?
 * Only while case-law search itself is on (the server refuses AI searches otherwise).
 */
function AiResearchSwitch() {
  const qc = useQueryClient();
  const settings = useSettings();
  const toggle = useMutation({
    mutationFn: setAiResearch,
    onSuccess: (next) => qc.setQueryData(["research-settings"], next),
  });
  const s = settings.data;
  if (!s) return null;
  const caseLawOn = s.a2aj_enabled;
  const on = caseLawOn && s.ai_research_enabled;
  return (
    <div className="rs-ai" role="group" aria-labelledby="rs-ai-label">
      <span className="rs-ai-state">
        Case-law search <b>{caseLawOn ? "On" : "Off"}</b>
      </span>
      <span className="rs-ai-switch">
        <Switch
          size="small"
          checked={on}
          disabled={!caseLawOn}
          loading={toggle.isPending}
          aria-labelledby="rs-ai-label"
          onChange={(v) => toggle.mutate(v)}
        />
        <span id="rs-ai-label">
          <RobotOutlined aria-hidden /> Let AI search case law
        </span>
        <b>{on ? "On" : "Off"}</b>
      </span>
      <span className="rs-ai-note">{caseLawOn ? AI_LIMITS : `Turn on case-law search first. ${AI_LIMITS}`}</span>
      {toggle.isError && <span className="rs-error">Could not change this: {toggle.error.message}</span>}
    </div>
  );
}

function withoutDoc(params: URLSearchParams) {
  const s = new URLSearchParams(params);
  s.delete("doc");
  return s.toString();
}

// ---------------------------------------------------------------- search form

function SearchForm({ initial, update }: { initial: SearchParams; update: Update }) {
  const [q, setQ] = useState(initial.q);
  const [st, setSt] = useState<SearchType>(initial.search_type);
  const [ds, setDs] = useState<string[]>(initial.datasets);
  const [from, setFrom] = useState(initial.start_date);
  const [to, setTo] = useState(initial.end_date);
  const [sort, setSort] = useState<SortOrder>(initial.sort);
  const coverage = useQuery({ queryKey: ["research-coverage"], queryFn: getCoverage, ...ONCE });

  function submit(e: FormEvent) {
    e.preventDefault();
    const t = q.trim();
    if (!t) return;
    update({
      rq: t,
      st: st === "full_text" ? undefined : st,
      ds: ds.length ? ds.join(",") : undefined,
      from: from || undefined,
      to: to || undefined,
      sort: sort === "default" ? undefined : sort,
      sel: undefined,
      doc: undefined,
    });
  }

  return (
    <form className="rs-form" onSubmit={submit} role="search" aria-label="Find case law">
      <div className="rs-form-row">
        <Input
          aria-label="Search words"
          placeholder={st === "name" ? "Party names, e.g. Bhasin v Hrynew" : "Words in the decision, e.g. duty of honest performance"}
          value={q}
          maxLength={500}
          onChange={(e) => setQ(e.target.value)}
          prefix={<SearchOutlined aria-hidden />}
          autoFocus={!initial.q}
        />
        <Button type="primary" htmlType="submit" disabled={!q.trim()}>
          Search
        </Button>
      </div>
      <div className="rs-gap">
        {GAP} —{" "}
        <a href={canliiSearchUrl(q.trim())} target="_blank" rel="noopener noreferrer">
          Search on CanLII
        </a>{" "}
        <span className="muted">(opens your browser)</span>
      </div>
      <div className="rs-filters">
        <Segmented<SearchType>
          size="small"
          aria-label="Search in"
          value={st}
          onChange={setSt}
          options={[
            { value: "full_text", label: "Full text" },
            { value: "name", label: "Name" },
          ]}
        />
        <Select
          mode="multiple"
          size="small"
          allowClear
          aria-label="Courts"
          placeholder={coverage.isError ? "Courts unavailable" : "All courts"}
          loading={coverage.isPending}
          value={ds}
          onChange={setDs}
          optionFilterProp="search"
          maxTagCount="responsive"
          className="rs-courts"
          popupMatchSelectWidth={360}
          options={(coverage.data?.results ?? []).map((c) => ({
            value: c.dataset,
            search: `${c.name} ${c.dataset}`,
            label: (
              <span>
                {c.name} <span className="mono muted">{c.dataset}</span>
              </span>
            ),
          }))}
        />
        <label className="rs-date">
          <span>From</span>
          <Input size="small" type="date" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="Decided from" />
        </label>
        <label className="rs-date">
          <span>To</span>
          <Input size="small" type="date" value={to} onChange={(e) => setTo(e.target.value)} aria-label="Decided to" />
        </label>
        <Select<SortOrder>
          size="small"
          aria-label="Sort"
          value={sort}
          onChange={setSort}
          popupMatchSelectWidth={false}
          options={[
            { value: "default", label: "Best match" },
            { value: "newest_first", label: "Newest first" },
            { value: "oldest_first", label: "Oldest first" },
          ]}
        />
      </div>
      <div className="rs-privacy muted">
        <InfoCircleOutlined aria-hidden /> {PRIVACY}
      </div>
    </form>
  );
}

// ---------------------------------------------------------------- results

function Results({
  code,
  p,
  search,
  sel,
  update,
}: {
  code: string;
  p: SearchParams;
  search: ReturnType<typeof useSearch>;
  sel: string;
  update: Update;
}) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  if (!p.q) return <p className="u5-hint rs-pad">Type words or party names and press Enter.</p>;
  if (search.isPending) return <p className="u5-hint rs-pad">Searching A2AJ…</p>;
  if (search.isError)
    return (
      <div className="rs-pad">
        <Alert
          type="error"
          showIcon
          title="Search failed"
          description={researchError(search.error)}
          action={
            <Button size="small" onClick={() => search.refetch()}>
              Try again
            </Button>
          }
        />
      </div>
    );
  const rows = search.data.results;
  return (
    <>
      <div className="au-head">
        Results <span className="num">{rows.length}</span>
        <span className="muted" style={{ fontWeight: 400 }}>
          for “{search.data.query}”
        </span>
      </div>
      {rows.length === 0 && (
        <p className="u5-hint rs-pad">
          No decisions found. Try other words, fewer filters, or{" "}
          <a href={canliiSearchUrl(p.q)} target="_blank" rel="noopener noreferrer">
            search on CanLII
          </a>
          .
        </p>
      )}
      {menu}
      <div onKeyDown={focusNav} className="rs-list">
        {rows.map((h) => (
          <ListRow
            key={h.citation}
            {...bind(() => hitItems(kit, code, h, { onRead: () => update({ sel: h.citation, doc: h.citation }), go: navigate }))}
            className="rs-row"
            selected={h.citation === sel}
            withLinks
            onClick={() => update({ sel: h.citation, doc: h.citation })}
            title={<i title={h.name}>{h.name}</i>}
            meta={<span className="mono">{h.citation}</span>}
            trailing={h.existing ? <SavedLink code={code} existing={h.existing} /> : undefined}
            secondary={
              <>
                <span className="rs-line">
                  {h.court}
                  {h.date && (
                    <>
                      {" · "}
                      <span className="num">{h.date}</span>
                    </>
                  )}
                  {h.citing_cases_count != null && (
                    <>
                      {" · "}Cited by <span className="num">{h.citing_cases_count}</span>
                    </>
                  )}
                  {h.citation2 && (
                    <>
                      {" · "}
                      <span className="mono">{h.citation2}</span>
                    </>
                  )}
                </span>
                {h.snippet.length > 0 && (
                  <span className="rs-snippet">
                    <Snippet segments={h.snippet} />
                  </span>
                )}
              </>
            }
          />
        ))}
      </div>
    </>
  );
}

// ---------------------------------------------------------------- reader

/** Split the text into paragraphs on line breaks (chunks are joined first so a split line stays whole). */
function paragraphs(text: string) {
  return text
    .split(/\n+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function Reader({ code, citation, reader }: { code: string; citation: string; reader: ReturnType<typeof useDocument> }) {
  if (reader.isPending)
    return (
      <div style={{ padding: 16 }}>
        <p className="u5-hint" style={{ padding: 0 }}>
          Reading {citation} from A2AJ…
        </p>
        <Skeleton active paragraph={{ rows: 8 }} />
      </div>
    );
  if (!reader.data)
    return (
      <div className="rs-pad">
        <Alert type="error" showIcon title={`Could not open ${citation}`} description={researchError(reader.error)} />
      </div>
    );
  const pages = reader.data.pages;
  const d = pages[0];
  const last = pages[pages.length - 1];
  const text = pages.map((x) => x.text).join("");
  return (
    <article className="rs-reader" aria-label={`${d.name}, ${d.citation}`}>
      <header className="rs-doc-head">
        <div className="rs-doc-name">{d.name}</div>
        <div className="mono">{[d.citation, d.citation2].filter(Boolean).join(" · ")}</div>
        <div className="muted">
          {d.court}
          {d.date && (
            <>
              {" · "}Decided <span className="num">{d.date}</span>
            </>
          )}
          {d.citing_cases_count != null && (
            <>
              {" · "}Cited by <span className="num">{d.citing_cases_count}</span>
            </>
          )}
        </div>
        <div className="rs-doc-links">
          {d.url && <ExternalLink href={d.url}>Official source</ExternalLink>}
          {d.canlii_url && <ExternalLink href={d.canlii_url}>Open on CanLII</ExternalLink>}
          {d.existing && <SavedLink code={code} existing={d.existing} />}
        </div>
      </header>
      <p className="warn-line rs-banner">
        <span className="dot m-warn" aria-hidden />
        <span>
          <strong>Unofficial copy</strong> via A2AJ. Check the official source before relying on it.
        </span>
      </p>
      <div className="rs-text">
        {paragraphs(text).map((t, i) => (
          <p key={i}>{t}</p>
        ))}
      </div>
      <div className="rs-more">
        {last.has_more ? (
          <>
            <Button size="small" loading={reader.isFetchingNextPage} onClick={() => reader.fetchNextPage()}>
              Load more
            </Button>
            <span className="muted">
              Showing the first <span className="num">{last.end.toLocaleString()}</span> characters.
            </span>
          </>
        ) : (
          <span className="muted">End of the text.</span>
        )}
        {reader.isFetchNextPageError && <span className="rs-error">Could not load more: {researchError(reader.error)}</span>}
      </div>
      {d.upstream_license && (
        <details className="rs-licence">
          <summary>Licence and source terms</summary>
          <p>{d.upstream_license}</p>
        </details>
      )}
    </article>
  );
}

/** The research reader for one citation, for use outside the research view (e.g. an AI suggestion's "Open text"). */
export function ResearchReader({ code, citation }: { code: string; citation: string }) {
  const settings = useSettings();
  const enabled = !!settings.data?.a2aj_enabled;
  const reader = useDocument(code, citation, enabled);
  if (settings.isPending) return <p className="u5-hint rs-pad">Loading…</p>;
  if (!enabled)
    return (
      <p className="u5-hint rs-pad">
        Case-law search is off, so the text can't be read here. Turn it on in <Link to="?view=research">Find case law</Link>, or
        use the CanLII or official links above.
      </p>
    );
  return <Reader code={code} citation={citation} reader={reader} />;
}

// ---------------------------------------------------------------- right: Save

export function ResearchSavePanel({ code, params }: { code: string; params: URLSearchParams }) {
  const citation = params.get("doc") || params.get("sel") || "";
  const p = useMemo(() => readSearch(params), [params]);
  // Read from the cache only (enabled: false, so no request): the hit from the results, else the open document.
  const hit = useSearch(code, p, false).data?.results.find((h) => h.citation === citation);
  const doc = useDocument(code, citation, false).data?.pages[0];
  const settings = useSettings();
  if (!settings.data?.a2aj_enabled) return <p className="u5-hint">Turn on case-law search to find and save decisions.</p>;
  if (!citation) return <p className="u5-hint">Select a result to save it to your authorities.</p>;
  const info: Pick<ResearchHit, "name" | "citation" | "court" | "date" | "existing"> | undefined = hit ?? doc;
  return <SaveForm key={citation} code={code} citation={citation} info={info} />;
}

function SaveForm({
  code,
  citation,
  info,
}: {
  code: string;
  citation: string;
  info?: Pick<ResearchHit, "name" | "citation" | "court" | "date" | "existing">;
}) {
  const qc = useQueryClient();
  const [caseNote, setCaseNote] = useState("");
  const [general, setGeneral] = useState("");
  const [importCopy, setImportCopy] = useState(true);
  const [done, setDone] = useState<(SaveResponse & { noted: boolean }) | null>(null);
  const existing = info?.existing ?? null;

  const save = useMutation({
    mutationFn: () =>
      saveDecision(code, {
        citation,
        case_note: caseNote.trim() || undefined,
        general_notes: existing ? undefined : general.trim() || undefined,
        import_copy: existing ? undefined : importCopy,
      }),
    onSuccess: (r) => {
      setDone({ ...r, noted: !!caseNote.trim() });
      setCaseNote("");
      setGeneral("");
      const ref: ExistingRef = { id: r.authority.id, citation: r.authority.neutral_citation || citation };
      qc.setQueryData(["authority", code, r.authority.id], r.authority);
      qc.invalidateQueries({ queryKey: ["authorities", code] });
      // Mark the decision saved in the cached results and reader (no new request to A2AJ).
      qc.setQueriesData<ResearchSearchResponse>({ queryKey: ["research-search", code] }, (old) =>
        old ? { ...old, results: old.results.map((h) => (h.citation === citation ? { ...h, existing: ref } : h)) } : old,
      );
      qc.setQueryData<InfiniteData<ResearchDocument, number>>(["research-doc", code, citation], (old) =>
        old ? { ...old, pages: old.pages.map((pg) => ({ ...pg, existing: ref })) } : old,
      );
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    setDone(null);
    save.mutate();
  }

  return (
    <>
      <div className="au-detail-head">
        <div className="au-name">{info?.name ?? citation}</div>
        <div className="mono muted">{citation}</div>
        {info && (info.court || info.date) && (
          <div className="muted" style={{ fontSize: 12 }}>
            {[info.court, info.date].filter(Boolean).join(" · ")}
          </div>
        )}
      </div>
      {done && (
        <div className="rs-done" role="status">
          <CheckCircleOutlined aria-hidden />{" "}
          <span>
            <b>{done.already_saved ? (done.noted ? "Already saved — note added" : "Already saved") : "Saved"}</b>
            {done.imported_label && (
              <>
                {" "}
                · imported copy <span className="mono">{done.imported_label}</span>
              </>
            )}
            <br />
            <RefLink to={authorityUrl(code, done.authority.id)} title="Open the authority in Arguments & law">
              Open <i>{done.authority.style_of_cause}</i>
            </RefLink>
          </span>
        </div>
      )}
      <PanelSection title="Save to authorities">
        {existing && !done && (
          <p className="rs-existing">
            <CheckCircleOutlined aria-hidden /> Already saved as{" "}
            <RefLink to={authorityUrl(code, existing.id)} title="Open the authority">
              <span className="mono">{existing.citation}</span>
            </RefLink>
            . Saving adds the case note only.
          </p>
        )}
        <form className="u5-form rs-save" onSubmit={submit}>
          <label className="au-paste-label" htmlFor="rs-case-note">
            Notes for this case
          </label>
          <div className="au-sub">
            Only visible in <span className="mono">{code}</span>
          </div>
          <Input.TextArea
            id="rs-case-note"
            autoSize={{ minRows: 3, maxRows: 10 }}
            maxLength={20000}
            value={caseNote}
            onChange={(e) => setCaseNote(e.target.value)}
            placeholder={`Why this decision matters in ${code}`}
          />
          <label className="au-paste-label" htmlFor="rs-general" style={{ marginTop: 12 }}>
            General notes — shared across all cases
          </label>
          <Input.TextArea
            id="rs-general"
            autoSize={{ minRows: 2, maxRows: 8 }}
            maxLength={20000}
            value={general}
            disabled={!!existing}
            onChange={(e) => setGeneral(e.target.value)}
            placeholder={existing ? "Edit general notes on the saved authority" : "What the decision stands for"}
          />
          <Checkbox
            checked={!!existing ? false : importCopy}
            disabled={!!existing}
            onChange={(e) => setImportCopy(e.target.checked)}
            style={{ marginTop: 12 }}
          >
            Import a copy so I can pin paragraphs
          </Checkbox>
          {!existing && importCopy && (
            <div className="au-ext-hint">Adds the unofficial text to {code}'s evidence as a Markdown file.</div>
          )}
          {save.isError && <Alert type="error" showIcon title={researchError(save.error)} style={{ marginTop: 12 }} />}
          <div className="u5-form-actions" style={{ marginTop: 12 }}>
            <Button type="primary" htmlType="submit" loading={save.isPending} disabled={!!existing && !caseNote.trim()}>
              {existing ? "Add note" : "Save"}
            </Button>
          </div>
        </form>
      </PanelSection>
    </>
  );
}
