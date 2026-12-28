import { RefLink } from "@caseorg/ui/links/RefLink";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { SourceLink } from "../draftsApi";
import { SourcesPanel } from "../SourcesPanel";
import { checkedFiles, toFix, type CitationRow } from "./citationWords";
import { ChooseSource } from "./ChooseSource";
import { FixButtons } from "./FixButtons";
import { CitationItem } from "./ToFix";
import type { CitationFixes } from "./useCitationFixes";
import type { Citations } from "./useCitations";
import "./citations.css";

/**
 * The Sources tab: what to fix, the files whose citations were checked, the table of authorities (`children`), and the
 * passages that are not in the text now. While there is no answer the linked passages are listed as they are.
 */
export function CitationSources({ code, links, citations, onShow, fixes, children }: {
  code: string;
  links: SourceLink[];
  citations: Citations;
  onShow?: (row: CitationRow, rows: CitationRow[]) => void;
  /** Changes the draft from here; left out where it is read-only. */
  fixes?: CitationFixes;
  children?: ReactNode;
}) {
  const { check, wish } = citations;
  const root = useRef<HTMLDivElement>(null);
  const answered = useRef(0);
  const rows = useMemo(() => check?.rows ?? [], [check]);
  const fix = useMemo(() => toFix(rows), [rows]);
  const files = useMemo(() => checkedFiles(rows), [rows]);
  // Open or closed by hand; the first one to fix is open until then.
  const [opened, setOpened] = useState<Record<string, boolean>>({});
  const isOpen = (row: CitationRow) => opened[row.key] ?? row.key === fix[0]?.key;

  useEffect(() => {
    if (!wish || wish.n === answered.current || !root.current) return;
    answered.current = wish.n;
    const row = [...fix, ...files].find((r) => r.state === wish.state);
    if (row) setOpened((o) => ({ ...o, [row.key]: true }));
    const find = () => root.current?.querySelector<HTMLElement>(`.cite-item[data-state="${wish.state}"]`)
      ?? root.current?.querySelector<HTMLElement>(".cite-law");
    // From another tab this one is still hidden for a moment, and nothing hidden can take the focus.
    const go = (tries: number) => {
      const el = find();
      if (el && !el.offsetParent && tries > 0) return void requestAnimationFrame(() => go(tries - 1));
      el?.focus({ preventScroll: true });
      el?.scrollIntoView({ block: "nearest" });
    };
    go(30);
  }, [wish, fix, files]);

  const item = (row: CitationRow) => (
    <CitationItem key={row.key} row={row} open={isOpen(row)} onToggle={() => setOpened((o) => ({ ...o, [row.key]: !isOpen(row) }))}
      onShow={onShow && ((r) => onShow(r, rows))}>
      {fixes && row.state !== "checked" && <FixButtons row={row} fixes={fixes} />}
    </CitationItem>
  );
  if (check?.state !== "ok") return <><SourcesPanel code={code} links={links} />{children}</>;
  return (
    <div ref={root}>
      {fix.length > 0 && (
        <PanelSection title="To fix" count={fix.length}>
          <ul className="cite-items" aria-label="Citations to fix">{fix.map(item)}</ul>
        </PanelSection>
      )}
      {files.length > 0 && (
        <PanelSection title="Evidence and letters" count={files.length}>
          <ul className="cite-items" aria-label="Citations checked by the app">{files.map(item)}</ul>
          <p className="cite-item-note cite-meaning">The app compared the words. It does not say that a source proves your point.</p>
        </PanelSection>
      )}
      {!fix.length && !files.length && !links.length && (
        <p className="muted u4-pad">No sources yet. Passages, links and labels such as EV-0042 p. 1 are listed here.</p>
      )}
      <div className="cite-law" tabIndex={-1}>{children}</div>
      {check.unused.length > 0 && (
        <PanelSection title="Not used in the text now" count={check.unused.length}>
          <p className="cite-item-note">These passages stay linked, and so do their limits on sharing.</p>
          <ul className="cite-items" aria-label="Passages not used now">
            {check.unused.map((u) => (
              <li key={u.link_id} className="cite-item cite-item--plain">
                <div className="cite-item-body">
                  <div className="cite-item-head">
                    <RefLink to={u.open_url} title="Open this passage in the reader"><span className="mono">{u.label}</span></RefLink>
                    {u.page_label && <span className="muted">{u.page_label}</span>}
                  </div>
                  {u.title && <div className="cite-item-title">{u.title}</div>}
                  <div className="cite-words is-cut">{u.original_quote}</div>
                </div>
              </li>
            ))}
          </ul>
        </PanelSection>
      )}
      {fixes && <ChooseSource code={code} links={links} row={fixes.choosing} onClose={() => fixes.choose(null)}
        onChoose={(row, source) => void fixes.run(row, "set_source", source)} />}
    </div>
  );
}
