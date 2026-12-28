import { CaretDownOutlined, CaretRightOutlined, SearchOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Button, Checkbox, Input, Modal, Radio, Spin } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { citeApi, defaultShortName, isInCase, type CiteFilter, type CiteForm, type CiteFormatted, type CiteSearchRow } from "./citeApi";
import { readParagraphs, savedPinpoint } from "./paragraphBox";
import "./cite.css";

interface Props {
  code: string;
  open: boolean;
  onClose: () => void;
  /** Called with the formatted citation; the editor inserts it at its cursor. */
  onInsert: (c: CiteFormatted) => void;
}

/** One selectable line in the list: an authority, one of its pinpoints, or a legislation section. */
interface Line {
  key: string;
  row: CiteSearchRow;
  depth: 0 | 1;
  /** For an authority line: its pinpoint lines (shown when expanded). */
  children?: Line[];
}

interface Group {
  title: string;
  lines: Line[];
}

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

function rowKey(r: CiteSearchRow): string {
  if (r.kind === "legislation") return `s${r.section_id}`;
  return r.pinpoint_id ? `a${r.authority_id}p${r.pinpoint_id}` : `a${r.authority_id}`;
}

/** Group the server's flat rows: authorities with their pinpoints nested, in "Used in this case" / "Other saved". */
function buildGroups(rows: CiteSearchRow[]): Group[] {
  const used: Line[] = [];
  const other: Line[] = [];
  const byAuthority = new Map<number, Line>();
  for (const r of rows) {
    const target = isInCase(r) ? used : other;
    if (r.kind === "case" && r.authority_id != null) {
      let parent = byAuthority.get(r.authority_id);
      if (r.pinpoint_id) {
        if (!parent) {
          // A pinpoint arrived before (or without) its authority row: make a parent from it.
          parent = {
            key: `a${r.authority_id}`,
            row: { ...r, pinpoint_id: null, label: r.sublabel || r.label, sublabel: null, preview: null },
            depth: 0,
            children: [],
          };
          byAuthority.set(r.authority_id, parent);
          target.push(parent);
        }
        parent.children!.push({ key: rowKey(r), row: r, depth: 1 });
      } else if (!parent) {
        parent = { key: rowKey(r), row: r, depth: 0, children: [] };
        byAuthority.set(r.authority_id, parent);
        target.push(parent);
      } else {
        parent.row = r; // the real authority row replaces a synthesised one
      }
    } else {
      target.push({ key: rowKey(r), row: r, depth: 0 });
    }
  }
  const groups: Group[] = [];
  if (used.length) groups.push({ title: "Used in this case", lines: used });
  if (other.length) groups.push({ title: "Other saved", lines: other });
  return groups;
}

/**
 * Insert a citation (step 8). Keyboard-first: type to search, ↑/↓ to move, → / ← to show or hide an
 * authority's pinpoints, Enter to insert the previewed citation, Esc to close.
 */
export function CitePicker({ code, open, onClose, onInsert }: Props) {
  const [q, setQ] = useState("");
  const [kind, setKind] = useState<CiteFilter>("all");
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [activeKey, setActiveKey] = useState<string | null>(null);
  const [form, setForm] = useState<CiteForm>("full");
  const [shortName, setShortName] = useState("");
  const [shortTouched, setShortTouched] = useState(false);
  const [establish, setEstablish] = useState(false);
  /** The paragraph typed for the active case, and whether the person confirmed a number the app is not sure of. */
  const [para, setPara] = useState("");
  const [looked, setLooked] = useState(false);
  const searchRef = useRef<HTMLInputElement | null>(null);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    setActiveKey(null);
    setForm("full");
    setEstablish(false);
    setShortTouched(false);
    // Focus after antd's open animation has mounted the input.
    // The last search is kept but selected, so typing replaces it.
    const t = setTimeout(() => {
      searchRef.current?.focus();
      searchRef.current?.select();
    }, 50);
    return () => clearTimeout(t);
  }, [open]);

  const dq = useDebounced(q.trim(), 200);
  const search = useQuery({
    queryKey: ["cite-search", code, dq, kind],
    queryFn: () => citeApi.search(code, dq, kind),
    enabled: open,
    placeholderData: keepPreviousData,
  });

  const groups = useMemo(() => buildGroups(search.data?.results ?? []), [search.data]);

  const visible = useMemo(() => {
    const out: Line[] = [];
    for (const g of groups)
      for (const l of g.lines) {
        out.push(l);
        if (l.children?.length && expanded.has(l.key)) out.push(...l.children);
      }
    return out;
  }, [groups, expanded]);

  const active = visible.find((l) => l.key === activeKey) ?? visible[0] ?? null;
  const row = active?.row ?? null;
  const isCase = row?.kind === "case";

  // The authority line for the active row (to prefill the short name from its style of cause).
  const authorityLabel = useMemo(() => {
    if (!row || row.kind !== "case") return "";
    for (const g of groups) for (const l of g.lines) if (l.row.authority_id === row.authority_id) return l.row.label;
    return row.label;
  }, [groups, row]);

  useEffect(() => {
    if (!shortTouched) setShortName(authorityLabel ? defaultShortName(authorityLabel) : "");
  }, [authorityLabel, shortTouched]);

  const takesPara = isCase && !row?.pinpoint_id && !!row?.has_text;
  const authorityId = row?.authority_id;
  useEffect(() => {
    setPara("");
    setLooked(false);
  }, [authorityId, open]);
  const typedPara = takesPara ? readParagraphs(para) : undefined;
  const dPara = useDebounced(para, 250);
  const saved = typedPara ? savedPinpoint(search.data?.results ?? [], authorityId, typedPara) : undefined;

  const dShort = useDebounced(shortName.trim(), 250);
  const fmtParams = row
    ? row.kind === "legislation"
      ? { section: row.section_id, form }
      : {
          authority: row.authority_id,
          pinpoint: row.pinpoint_id ?? saved?.pinpoint_id ?? null,
          ...(typedPara && !saved ? { pin_start: typedPara.start, pin_end: typedPara.end, typed: looked } : {}),
          form,
          short_name: dShort,
          establish_short: form === "full" && establish,
        }
    : null;
  const preview = useQuery({
    queryKey: ["cite-format", code, fmtParams],
    queryFn: () => citeApi.format(code, fmtParams!),
    enabled: open && !!fmtParams && typedPara !== null && (!takesPara || dPara === para),
    retry: (n, e) => n < 2 && !(e instanceof ApiError && e.status < 500),
    placeholderData: keepPreviousData,
  });
  /** The app did not read this number with certainty: the person looks at the copy and says so. */
  const unsure = !!typedPara && !saved && !looked && preview.error instanceof ApiError && preview.error.status === 409;
  const ready = typedPara !== null && (!takesPara || dPara === para) && !!preview.data && !preview.isPlaceholderData && !preview.isFetching;

  function insert() {
    if (!ready || !preview.data) return;
    onInsert(preview.data);
    onClose();
  }

  function move(delta: number) {
    if (!visible.length) return;
    const i = active ? visible.indexOf(active) : -1;
    const next = visible[Math.max(0, Math.min(visible.length - 1, i + delta))];
    setActiveKey(next.key);
    listRef.current?.querySelector(`[data-key="${next.key}"]`)?.scrollIntoView({ block: "nearest" });
  }

  function toggle(key: string, to?: boolean) {
    setExpanded((prev) => {
      const s = new Set(prev);
      const on = to ?? !s.has(key);
      if (on) s.add(key);
      else s.delete(key);
      return s;
    });
  }

  function onKeyDown(e: React.KeyboardEvent) {
    const target = e.target as HTMLElement;
    const inShortName = target.dataset.citeShort === "1"; // also the Paragraph box: ← and → move in its text
    if (e.key === "ArrowDown") {
      e.preventDefault();
      move(1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      move(-1);
    } else if (e.key === "ArrowRight" && !inShortName && active?.children?.length) {
      if ((target as HTMLInputElement).selectionStart === (target as HTMLInputElement).value?.length || target.tagName !== "INPUT") {
        e.preventDefault();
        toggle(active.key, true);
      }
    } else if (e.key === "ArrowLeft" && !inShortName && active && target.tagName !== "INPUT") {
      e.preventDefault();
      if (active.depth === 1) {
        const parent = visible.find((l) => l.children?.includes(active));
        if (parent) setActiveKey(parent.key);
      } else toggle(active.key, false);
    } else if (e.key === "Enter" && (target.tagName === "INPUT" || target.dataset.citeRow === "1")) {
      e.preventDefault();
      insert();
    }
  }

  const pinCount = (l: Line) => l.children?.length ?? 0;

  return (
    <Modal
      open={open}
      onCancel={onClose}
      title="Insert citation"
      width={760}
      destroyOnHidden
      // The editor takes focus back itself (at its cursor); antd would return it to the toolbar button.
      focusable={{ focusTriggerAfterClose: false }}
      footer={
        <div className="cite-footer">
          <span className="cite-keys">↑↓ move · → pinpoints · Enter insert · Esc close</span>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="primary" disabled={!ready} onClick={insert}>
            Insert citation
          </Button>
        </div>
      }
    >
      <div className="cite-picker" onKeyDown={onKeyDown}>
        <div className="cite-searchbar">
          <Input
            ref={(el) => {
              searchRef.current = el?.input ?? null;
            }}
            prefix={<SearchOutlined aria-hidden />}
            placeholder="Search saved cases and legislation (style of cause, citation, section)…"
            aria-label="Search citations"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setActiveKey(null);
            }}
            allowClear
          />
          <PickMenu<CiteFilter>
            outlined
            label="Show"
            value={kind}
            onChange={(v) => {
              setKind(v);
              setActiveKey(null);
            }}
            options={[
              { value: "all", label: "All" },
              { value: "case", label: "Cases" },
              { value: "legislation", label: "Legislation" },
            ]}
          />
        </div>

        <div className="cite-list" ref={listRef} role="listbox" aria-label="Citable items">
          {search.isLoading && <Spin size="small" />}
          {search.isError && (
            <div className="cite-empty" role="alert">
              <WarningOutlined aria-hidden /> Could not search: {(search.error as Error).message}
            </div>
          )}
          {!search.isLoading && !search.isError && groups.length === 0 && (
            <div className="cite-empty">
              {dq ? `Nothing saved matches “${dq}”.` : "No saved cases or legislation in this case yet."}
            </div>
          )}
          {groups.map((g) => (
            <div key={g.title} role="group" aria-label={g.title}>
              <div className="cite-group">{g.title}</div>
              {g.lines.map((l) => (
                <div key={l.key}>
                  <CiteLine
                    line={l}
                    active={active?.key === l.key}
                    expanded={expanded.has(l.key)}
                    pins={pinCount(l)}
                    onActivate={() => setActiveKey(l.key)}
                    onToggle={() => toggle(l.key)}
                  />
                  {expanded.has(l.key) &&
                    l.children?.map((c) => (
                      <CiteLine
                        key={c.key}
                        line={c}
                        active={active?.key === c.key}
                        expanded={false}
                        pins={0}
                        onActivate={() => setActiveKey(c.key)}
                      />
                    ))}
                </div>
              ))}
            </div>
          ))}
        </div>

        <div className="cite-options">
          <Radio.Group
            size="small"
            value={form}
            onChange={(e) => setForm(e.target.value as CiteForm)}
            aria-label="Citation form"
            optionType="button"
            options={[
              { value: "full", label: "Full citation" },
              { value: "short", label: "Short form" },
            ]}
          />
          {takesPara && (
            <label className="cite-short">
              <span>Paragraph</span>
              <Input
                size="small"
                data-cite-short="1"
                value={para}
                placeholder="15 or 15–17"
                status={typedPara === null ? "error" : undefined}
                aria-invalid={typedPara === null}
                aria-describedby="cite-para-note"
                onChange={(e) => {
                  setPara(e.target.value);
                  setLooked(false);
                }}
                aria-label="Paragraph"
              />
            </label>
          )}
          {isCase && (
            <>
              <label className="cite-short">
                <span>Short name</span>
                <Input
                  size="small"
                  data-cite-short="1"
                  value={shortName}
                  onChange={(e) => {
                    setShortName(e.target.value);
                    setShortTouched(true);
                  }}
                  aria-label="Short name"
                  className="cite-short"
                />
              </label>
              <Checkbox checked={establish} disabled={form !== "full"} onChange={(e) => setEstablish(e.target.checked)}>
                Establish short form
              </Checkbox>
            </>
          )}
        </div>

        <div id="cite-para-note" className="cite-para-note" role="status">
          {typedPara === null && "Type one paragraph, such as 15, or a range, such as 15–17."}
          {saved && <>Your pinpoint on this paragraph is cited: “{saved.preview}”</>}
          {(unsure || looked) && typedPara && row && (
            <>
              {unsure && <>The app is not sure of this number. </>}
              <a href={`/c/${code}/authorities?id=${row.authority_id}&part=decision`} target="_blank" rel="noopener noreferrer">Look at the copy</a>{" "}
              <Checkbox checked={looked} onChange={(e) => setLooked(e.target.checked)}>
                I looked: the number is right
              </Checkbox>
            </>
          )}
        </div>

        <div className="cite-preview" aria-live="polite">
          <div className="cite-preview-label">Preview · McGill-style</div>
          {!row && <div className="cite-muted">Choose a case, pinpoint or section.</div>}
          {row && preview.isError && !unsure && (
            <div className="cite-warn" role="alert">
              <WarningOutlined aria-hidden /> Could not format: {(preview.error as Error).message}
            </div>
          )}
          {row && preview.data && typedPara !== null && !unsure && (
            <>
              <div className={`cite-preview-text${ready ? "" : " is-stale"}`}>
                {preview.data.segments.map((s, i) => (s.italic ? <em key={i}>{s.text}</em> : <span key={i}>{s.text}</span>))}
                {!ready && <span className="cite-muted"> (updating…)</span>}
              </div>
              {preview.data.warnings.length > 0 && (
                <ul className="cite-warnings" aria-label="Warnings">
                  {preview.data.warnings.map((w) => (
                    <li key={w} className="cite-warn">
                      <WarningOutlined aria-hidden /> <span className="cite-warn-word">Check:</span> {w}
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </div>
      </div>
    </Modal>
  );
}

function CiteLine({
  line,
  active,
  expanded,
  pins,
  onActivate,
  onToggle,
}: {
  line: Line;
  active: boolean;
  expanded: boolean;
  pins: number;
  onActivate: () => void;
  onToggle?: () => void;
}) {
  const r = line.row;
  const kindWord = r.kind === "legislation" ? "Legislation" : line.depth === 1 ? "Pinpoint" : "Case";
  return (
    <div
      data-key={line.key}
      data-cite-row="1"
      role="option"
      aria-selected={active}
      aria-expanded={pins ? expanded : undefined}
      tabIndex={-1}
      className={`cite-row${active ? " is-active" : ""}${line.depth ? " is-pin" : ""}`}
      onClick={onActivate}
    >
      {pins > 0 ? (
        <button
          type="button"
          className="cite-twisty"
          aria-label={expanded ? "Hide pinpoints" : `Show ${pins} pinpoint${pins === 1 ? "" : "s"}`}
          onClick={(e) => {
            e.stopPropagation();
            onActivate();
            onToggle?.();
          }}
        >
          {expanded ? <CaretDownOutlined /> : <CaretRightOutlined />}
        </button>
      ) : (
        <span className="cite-twisty" aria-hidden />
      )}
      <span className="cite-kind">{kindWord}</span>
      <span className="cite-main">
        <span className="cite-label">{r.label}</span>
        {r.sublabel && <span className="cite-sub"> · {r.sublabel}</span>}
        {pins > 0 && !expanded && <span className="cite-sub"> · {pins} pinpoint{pins === 1 ? "" : "s"}</span>}
        {r.preview && (
          <span className="cite-snippet" title={r.preview}>
            {r.preview}
          </span>
        )}
      </span>
    </div>
  );
}
