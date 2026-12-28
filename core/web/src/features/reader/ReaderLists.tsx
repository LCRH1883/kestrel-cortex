import { shownWords } from "@caseorg/viewers/pdf/cite";
import { byPassage } from "@caseorg/viewers/pdf/linkTargets";
import { CheckOutlined } from "@caseorg/ui/icons";
import { Skeleton } from "antd";
import { useMemo, useState, type KeyboardEvent, type ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ContextMenu, type ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { targetHref, type EvidenceUse } from "@caseorg/viewers/pdf/types";
import { LIST_ROW_SELECTOR, ListRow } from "@caseorg/ui/shell/parts";
import type { SectionBlock } from "@caseorg/viewers/source/types";
import { DirectionDot } from "../evidence/StatusDot";

/** ↑/↓ move between the rows of a list and activate the row, as selecting with the mouse would. */
export function arrowNav(e: KeyboardEvent<HTMLElement>) {
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const rows = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>(LIST_ROW_SELECTOR));
  if (!rows.length) return;
  e.preventDefault();
  const i = rows.indexOf(document.activeElement as HTMLButtonElement);
  const next = rows[e.key === "ArrowDown" ? Math.min(rows.length - 1, i + 1) : Math.max(0, i - 1)];
  next.focus();
  next.click();
}

/** A page reference short enough for the row's meta slot; section locators and transcript lines go on the second line. */
export const pageOf = (u: EvidenceUse) =>
  u.page_start && u.anchor_kind !== "region" && !/^(image|TR-)/.test(u.locator_label ?? "")
    ? u.page_end && u.page_end !== u.page_start
      ? `pp. ${u.page_start}–${u.page_end}`
      : `p. ${u.page_start}`
    : undefined;

/** Second line of a passage row: the locator when it is not a page, then the quote. */
export const passageLine = (u: EvidenceUse) =>
  [pageOf(u) ? "" : u.locator_label ?? "", u.quote ? `“${shownWords(u)}”` : u.anchor_kind === "region" ? "Image region" : ""]
    .filter(Boolean)
    .join(" · ");

/**
 * A list row whose title itself holds links (claim IDs). ListRow's `withLinks` keeps the title
 * inside its button, so this row puts the hit button on the lead (the direction dots) and the
 * links beside it; the button is stretched over the row and the links sit above it, as in ListRow.
 */
export function LinkedTitleRow({
  role,
  selected,
  lead,
  links,
  rest,
  meta,
  secondary,
  hitLabel,
  onClick,
}: {
  role?: string;
  selected?: boolean;
  /** Inside the row's button, e.g. direction dots. */
  lead: ReactNode;
  links: ReactNode;
  /** Plain text after the links, still on the title line. */
  rest?: ReactNode;
  meta?: ReactNode;
  secondary?: ReactNode;
  /** What activating the row does, for screen readers. */
  hitLabel: string;
  onClick: () => void;
}) {
  const current = selected ? "true" : undefined;
  return (
    <div role={role} className={`lr${secondary ? " lr-2" : ""} lr--links`} aria-current={current}>
      <span className="lr-line">
        <span className="lr-title">
          <span className="rd-line">
            <button type="button" className="lr-hit" aria-current={current} aria-label={hitLabel} onClick={onClick}>
              <span className="rd-line">{lead}</span>
            </button>
            {links}
            {rest}
          </span>
        </span>
        {meta && <span className="lr-meta">{meta}</span>}
      </span>
      {secondary && <span className="lr-secondary">{secondary}</span>}
    </div>
  );
}

/** Pages of a paged source, with OCR pages and linked passages counted per page. */
export function PagesList({
  count,
  page,
  ocrPages,
  uses,
  seen,
  onPage,
}: {
  count: number;
  page: number;
  ocrPages: number[];
  uses: EvidenceUse[];
  /** Pages this person has seen (reading progress); each gets a tick. */
  seen?: number[];
  onPage: (p: number) => void;
}) {
  const seenSet = useMemo(() => new Set(seen ?? []), [seen]);
  const perPage = useMemo(() => {
    const m = new Map<number, number>();
    for (const u of uses) {
      if (!u.page_start) continue;
      for (let p = u.page_start; p <= (u.page_end ?? u.page_start); p++) m.set(p, (m.get(p) ?? 0) + 1);
    }
    return m;
  }, [uses]);
  return (
    <div role="list" aria-label="Pages" onKeyDown={arrowNav} className="rd-list">
      {Array.from({ length: count }, (_, i) => i + 1).map((p) => (
        <ListRow
          key={p}
          role="listitem"
          selected={p === page}
          title={<span className="num">Page {p}</span>}
          meta={ocrPages.includes(p) || seenSet.has(p) ? (
            <>
              {ocrPages.includes(p) && "OCR text"}
              {ocrPages.includes(p) && seenSet.has(p) && " · "}
              {seenSet.has(p) && <span className="page-seen"><CheckOutlined aria-hidden /> Seen</span>}
            </>
          ) : undefined}
          trailing={
            perPage.get(p) ? (
              <span className="num muted" title={`${perPage.get(p)} passage link(s)`}>
                {perPage.get(p)} linked
              </span>
            ) : undefined
          }
          onClick={() => onPage(p)}
        />
      ))}
    </div>
  );
}

/** Passages of this source that are linked to allegations; selecting one opens it. */
export function PassagesList({
  code,
  uses,
  loading,
  anchor,
  onSelect,
  empty,
  menu,
}: {
  code: string;
  uses: EvidenceUse[];
  loading?: boolean;
  anchor?: number;
  onSelect: (u: EvidenceUse) => void;
  empty: ReactNode;
  /** Right-click menu of one passage (all its uses). */
  menu?: (group: EvidenceUse[]) => ContextMenuItem[];
}) {
  const passages = useMemo(() => byPassage(uses).sort((a, b) =>
    (a[0].page_start ?? 0) - (b[0].page_start ?? 0) || a[0].anchor_id - b[0].anchor_id), [uses]);
  if (loading) return <div className="pad"><Skeleton active /></div>;
  if (!passages.length) return <div className="empty-line">{empty}</div>;
  return (
    <div role="list" aria-label="Linked passages" onKeyDown={arrowNav} className="rd-list">
      {passages.map((group) => {
        const u = group[0];
        const row = (
          <LinkedTitleRow
            key={u.anchor_id}
            role="listitem"
            selected={group.some((g) => g.anchor_id === anchor)}
            lead={group.map((g) => (
              <DirectionDot key={g.id} direction={g.direction} label={g.direction_label} />
            ))}
            links={
              <span className="mono">
                {group.map((g, i) => (
                  <span key={g.id}>
                    {i > 0 && ", "}
                    <RefLink to={targetHref(code, g)} title={`Open ${g.target}`}>
                      {g.claim ?? g.target}
                    </RefLink>
                  </span>
                ))}
              </span>
            }
            meta={pageOf(u) && <span className="mono">{pageOf(u)}</span>}
            secondary={passageLine(u)}
            hitLabel={`Open passage ${[group.map((g) => g.target).join(", "), pageOf(u)].filter(Boolean).join(" · ")}`}
            onClick={() => onSelect(u)}
          />
        );
        return menu ? (
          <ContextMenu key={u.anchor_id} items={() => menu(group)} label={`Actions for passage ${pageOf(u) ?? ""}`.trim()}>
            {row}
          </ContextMenu>
        ) : (
          row
        );
      })}
    </div>
  );
}

/** Headings of a section source (HTML, Markdown); selecting one scrolls the viewer to it. */
export function OutlineList({ blocks, onSelect }: { blocks: SectionBlock[]; onSelect: (b: SectionBlock) => void }) {
  const [current, setCurrent] = useState<number>();
  const headings = blocks.filter((b) => b.type === "heading");
  if (!headings.length) return <div className="empty-line">This source has no headings.</div>;
  return (
    <div role="list" aria-label="Outline" onKeyDown={arrowNav} className="rd-list">
      {headings.map((b) => (
        <ListRow
          key={b.id}
          role="listitem"
          selected={current === b.id}
          style={{ paddingLeft: 10 + Math.min(2, b.heading_path.length) * 12 }}
          title={b.text}
          meta={b.line_start ? <span className="num">line {b.line_start}</span> : undefined}
          onClick={() => {
            setCurrent(b.id);
            onSelect(b);
          }}
        />
      ))}
    </div>
  );
}
