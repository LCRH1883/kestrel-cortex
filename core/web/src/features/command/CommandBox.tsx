import { SearchOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Input, Modal, Popover, Tooltip } from "antd";
import type { InputRef } from "antd";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import type { Proceeding } from "@caseorg/api-client/api";
import { proceedingName, proceedingShort } from "@caseorg/ui/cases/proceedingName";
import { ALL_PLACES } from "@caseorg/ui/shell/navPlaces";
import { useNoteWindow } from "@caseorg/ui/notes/noteWindow";
import { useOpenAi } from "../ai/aiHere";
import { useImportDrawer } from "../evidence/ImportDrawer";
import { SearchOperatorHelp } from "../search/SearchOperatorHelp";
import { runSearch } from "../search/searchApi";
import { goTo, kindWord, topResults, matchActions, matchScore, navTargets, searchHref, type Action, type Target } from "./commandItems";
import "./command.css";

const ACTIONS: Action[] = [
  { key: "add", label: "Add files…", words: "import upload documents evidence email mail letters chat export" },
  { key: "note", label: "New note…", words: "write memo jot notepad", needsCase: true },
  { key: "start", label: "Start a case…", words: "new create case" },
  { key: "ai", label: "Ask AI about this case…", words: "ai question assistant", needsCase: true },
];

const RESULTS = 6;

interface Row {
  id: string;
  section: string;
  kind?: string;
  label: ReactNode;
  detail?: string;
  run: () => void;
}

/**
 * Search and go to (⌘K): a button in the sidebar that opens one box over the page. One place to search the case, go to any screen, switch case or start an action.
 * Typing shows matching screens and cases, the top search results and actions; Enter opens the highlighted
 * row, which is "Search …" unless the query names a screen. The full search page is one row away.
 */
export function CommandBox({
  code,
  cases,
  collapsed,
  onSwitchCase,
  onStartCase,
}: {
  code?: string;
  cases: Proceeding[];
  /** Icon only, in the collapsed sidebar. */
  collapsed?: boolean;
  onSwitchCase: (code: string) => void;
  onStartCase: () => void;
}) {
  const navigate = useNavigate();
  const location = useLocation();
  const openAi = useOpenAi();
  const notes = useNoteWindow();
  const openImport = useImportDrawer();
  const input = useRef<InputRef>(null);
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [sel, setSel] = useState(0);
  const [debounced, setDebounced] = useState("");
  const active = cases.find((p) => p.code === code);
  const q = query.trim();

  // On /c/:code/search?q=… the box shows the query being displayed (back/forward, links, edits on the page).
  const onSearchPage = /^\/c\/[^/]+\/search/.test(location.pathname);
  const urlQuery = onSearchPage ? new URLSearchParams(location.search).get("q") ?? "" : null;
  useEffect(() => {
    if (urlQuery !== null) setQuery(urlQuery);
  }, [urlQuery]);

  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(q), 250);
    return () => window.clearTimeout(t);
  }, [q]);

  // ⌘K / Ctrl+K opens the box from anywhere.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const searching = open && !!code && debounced.length >= 2 && debounced === q;
  const search = useQuery({
    queryKey: ["command-search", code, debounced],
    queryFn: () => runSearch(code!, debounced, "auto", 1, true),
    enabled: searching,
    staleTime: 30_000,
  });

  function finish(clear = true) {
    setOpen(false);
    if (clear) setQuery("");
  }
  const go = (to: string) => () => {
    finish();
    navigate(to);
  };

  const targets = useMemo<Target[]>(() => navTargets(ALL_PLACES, code), [code]);
  const caseTargets = useMemo<Target[]>(
    () => cases.filter((p) => p.code !== code).map((p) => ({ key: `case:${p.code}`, label: proceedingName(p), to: p.code, words: p.code })),
    [cases, code],
  );

  const rows: Row[] = [];
  const goRows: Row[] = [
    ...goTo(q, targets, 4).map((t) => ({ id: t.key, section: "Go to", label: t.label, detail: t.detail, run: go(t.to) })),
    ...goTo(q, caseTargets, 2).map((t) => ({
      id: t.key,
      section: "Go to",
      label: `Switch to ${t.label}`,
      run: () => {
        finish();
        onSwitchCase(t.to);
      },
    })),
  ];
  const searchRow: Row | null =
    code && q
      ? {
          id: "search",
          section: "Search",
          label: (
            <>
              Search {active ? proceedingName(active) : code} for “<b>{q}</b>”
            </>
          ),
          detail: search.data && search.data.query === debounced ? `${search.data.total} results` : undefined,
          run: () => {
            finish(false);
            navigate(searchHref(code, q, onSearchPage ? location.search : null));
          },
        }
      : null;
  // The query names a screen (a part of its label starts with it): going there comes first.
  const strong = goRows.length > 0 && matchScore(q, String(goRows[0].label)) >= 3;
  if (strong) rows.push(...goRows);
  if (searchRow) rows.push(searchRow);
  if (!strong) rows.push(...goRows);
  const results = searching && search.data?.query === debounced ? topResults(search.data.results, RESULTS) : [];
  results.forEach((r) =>
    rows.push({
      id: `r:${r.kind}:${r.key}`,
      section: "Top results",
      kind: kindWord(r.kind, r.area),
      label: (
        <>
          {r.label && <span className="mono">{r.label}</span>} {r.title || r.excerpt || r.snippet}
        </>
      ),
      run: go(r.url),
    }),
  );
  for (const a of matchActions(q, ACTIONS, !!code)) {
    rows.push({
      id: `a:${a.key}`,
      section: "Actions",
      label: a.label,
      run: () => {
        finish();
        if (a.key === "add") openImport(code);
        if (a.key === "note" && code) notes?.newNote({ code });
        if (a.key === "start") onStartCase();
        // Ask in the ✦ AI view of the screen you are on; outside a case screen, from the case's Home.
        if (a.key === "ai" && code) {
          if (location.pathname.startsWith("/c/")) openAi();
          else navigate(`/c/${encodeURIComponent(code)}`);
        }
      },
    });
  }

  const current = Math.min(sel, Math.max(rows.length - 1, 0));
  useEffect(() => setSel(0), [q]);

  function onKeyDown(e: ReactKeyboardEvent) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (rows.length) setSel((current + (e.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      rows[current]?.run();
    }
  }

  const listId = "cmd-list";
  const optionId = (i: number) => `cmd-opt-${i}`;
  const waiting = searching && search.isFetching && results.length === 0;

  return (
    <>
      <Tooltip title={collapsed ? "Search or jump to… (⌘K)" : undefined} placement="right">
        <button type="button" className="cmd-open" aria-haspopup="dialog" aria-expanded={open} aria-keyshortcuts="Meta+K Control+K"
          aria-label={active ? `Search ${proceedingName(active)}, go to a screen or run an action` : "Go to a screen or run an action"}
          onClick={() => setOpen(true)}>
          <SearchOutlined />
          {!collapsed && <>
            <span className="cmd-open-text">{urlQuery || "Search or jump to…"}</span>
            <kbd>⌘K</kbd>
          </>}
        </button>
      </Tooltip>
      <Modal open={open} onCancel={() => setOpen(false)} footer={null} closable={false} width={720} destroyOnHidden
        className="cmd" title={<span className="sr-only">Search or jump to</span>}
        afterOpenChange={(now) => { if (now) input.current?.focus({ cursor: "all" }); }}>
        <Input
          ref={input}
          size="large"
          variant="borderless"
          role="combobox"
          aria-expanded={rows.length > 0}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={rows.length ? optionId(current) : undefined}
          aria-label={active ? `Search ${proceedingName(active)}, go to a screen or run an action` : "Go to a screen or run an action"}
          prefix={<SearchOutlined />}
          suffix={<>{active && <span className="cmd-where">In {proceedingShort(active)}</span>}<kbd>esc</kbd></>}
          placeholder="Search or jump to…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={onKeyDown}
        />
        <ul id={listId} role="listbox" aria-label="Suggestions" className="cmd-list">
          {rows.map((row, i) => (
            <li key={row.id} role="presentation">
              {(i === 0 || rows[i - 1].section !== row.section) && row.section !== "Search" && (
                <div className="cmd-section" role="presentation">{row.section}</div>
              )}
              <div
                id={optionId(i)}
                role="option"
                aria-selected={i === current}
                className="cmd-row"
                ref={(el) => { if (el && i === current) el.scrollIntoView({ block: "nearest" }); }}
                onMouseMove={() => { if (i !== current) setSel(i); }}
                onClick={row.run}
              >
                {row.kind && <span className="cmd-kind">{row.kind}</span>}
                <span className="cmd-label">{row.label}</span>
                {row.detail && <span className="cmd-detail">{row.detail}</span>}
              </div>
            </li>
          ))}
        </ul>
        {waiting && <p className="cmd-hint" role="status">Searching…</p>}
        {searching && search.isError && <p className="cmd-hint" role="status">Search is not available right now.</p>}
        <div className="cmd-foot">
          <span><kbd>↑</kbd> <kbd>↓</kbd> Move</span>
          <span><kbd>↵</kbd> Open</span>
          <span><kbd>esc</kbd> Close</span>
          {code && (
            <Popover trigger={["hover", "click"]} placement="topRight" content={<div style={{ maxWidth: 420 }}><SearchOperatorHelp /></div>}>
              <button type="button" className="cmd-tips">Search tips</button>
            </Popover>
          )}
        </div>
      </Modal>
    </>
  );
}
