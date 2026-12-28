import { CheckOutlined, DeleteOutlined, PlusOutlined, SearchOutlined, SwitchIcon, UnorderedListOutlined } from "../icons";
import { Input, Popover, Tooltip, type InputRef } from "antd";
import { useId, useRef, useState, type KeyboardEvent } from "react";
import type { Proceeding } from "@caseorg/api-client/api";
import { caseLetters, proceedingLine, proceedingName, proceedingShort } from "./proceedingName";
import "./caseMenu.css";

/**
 * The case switcher at the top of the sidebar: which case is open, and a menu to open another, start one, list them all
 * or see the deleted ones. In the collapsed sidebar only the case's letters show.
 */
export function CaseMenu({ cases, active, loading, collapsed, onOpen, onStart, onAll, onDeleted }: {
  cases: Proceeding[];
  active?: Proceeding;
  loading?: boolean;
  collapsed?: boolean;
  onOpen: (code: string) => void;
  onStart: () => void;
  onAll: () => void;
  onDeleted: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [sel, setSel] = useState(0);
  const input = useRef<InputRef>(null);
  const button = useRef<HTMLButtonElement>(null);
  const listId = useId();
  const q = query.trim().toLowerCase();
  const shown = cases.filter((p) => !q || `${p.code} ${proceedingLine(p)}`.toLowerCase().includes(q));
  const current = Math.min(sel, Math.max(shown.length - 1, 0));

  function change(next: boolean) {
    setOpen(next);
    setQuery("");
    setSel(Math.max(0, cases.findIndex((p) => p.code === active?.code)));
  }
  function run(go: () => void) {
    change(false);
    go();
  }
  function onKey(e: KeyboardEvent) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (shown.length) setSel((current + (e.key === "ArrowDown" ? 1 : shown.length - 1)) % shown.length);
    } else if (e.key === "Enter" && shown[current]) {
      e.preventDefault();
      run(() => onOpen(shown[current].code));
    } else if (e.key === "Escape") {
      e.preventDefault();
      change(false);
      button.current?.focus();
    }
  }

  const name = active ? proceedingShort(active) : loading ? "Opening…" : "Choose a case";
  const menu = (
    <div className="case-menu">
      <Input ref={input} role="combobox" aria-expanded aria-controls={listId} aria-autocomplete="list" aria-label="Find a case"
        aria-activedescendant={shown.length ? `${listId}-${current}` : undefined}
        placeholder="Find a case" prefix={<SearchOutlined />} value={query}
        onChange={(e) => { setQuery(e.target.value); setSel(0); }} onKeyDown={onKey} />
      <div className="case-menu-group">Your cases</div>
      <ul id={listId} role="listbox" aria-label="Cases" className="case-menu-list">
        {shown.map((p, i) => (
          <li key={p.code} id={`${listId}-${i}`} role="option" aria-selected={i === current} className="case-menu-item"
            aria-current={p.code === active?.code ? "true" : undefined}
            onMouseEnter={() => setSel(i)} onClick={() => run(() => onOpen(p.code))}>
            <span className={`case-square${p.code === active?.code ? "" : " case-square--quiet"}`} aria-hidden>{caseLetters(proceedingShort(p))}</span>
            <span className="case-menu-text">
              <span className="case-menu-name" title={proceedingName(p)}>{proceedingName(p)}</span>
              <span className="case-menu-meta">{caseMeta(p)}{p.code === active?.code ? " · Open now" : ""}</span>
            </span>
            {p.code === active?.code && <CheckOutlined className="case-menu-tick" />}
          </li>
        ))}
      </ul>
      {!shown.length && <p className="case-menu-none">{cases.length ? "No case matches." : "No cases yet."}</p>}
      <div className="case-menu-actions" role="group" aria-label="Case actions">
        <button type="button" onClick={() => run(onStart)}><PlusOutlined /> Start a case…</button>
        {active && <button type="button" onClick={() => run(onAll)}><UnorderedListOutlined /> All cases</button>}
        {active && <button type="button" onClick={() => run(onDeleted)}><DeleteOutlined /> Deleted cases</button>}
      </div>
    </div>
  );
  return (
    <Popover open={open} onOpenChange={change} trigger="click" placement={collapsed ? "rightTop" : "bottomLeft"} arrow={false}
      content={menu} destroyOnHidden rootClassName="case-menu-pop"
      afterOpenChange={(now) => { if (now) input.current?.focus({ cursor: "all" }); }}>
      <Tooltip title={collapsed || !active ? undefined : proceedingName(active)} placement="right" mouseEnterDelay={0.6} open={open ? false : undefined}>
        <button ref={button} type="button" className="case-switch" aria-haspopup="dialog" aria-expanded={open}
          aria-label={active ? `Case: ${proceedingName(active)}. Change case` : "Choose a case"}>
          <span className="case-square" aria-hidden>{active ? caseLetters(proceedingShort(active)) : "?"}</span>
          {!collapsed && <>
            <span className="case-menu-text">
              <span className="case-menu-name">{name}</span>
              {active && <span className="case-menu-meta">{caseMeta(active)}</span>}
            </span>
            <SwitchIcon className="case-switch-mark" />
          </>}
        </button>
      </Tooltip>
    </Popover>
  );
}

/** "S-258101 · Demo", "Not filed". Demo cases hold invented data and can be removed in Settings. */
function caseMeta(p: Proceeding): string {
  return [p.court_file_number || "Not filed", p.is_synthetic && "Demo"].filter(Boolean).join(" · ");
}
