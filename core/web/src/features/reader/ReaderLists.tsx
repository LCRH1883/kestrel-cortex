import { SearchOutlined } from "@ant-design/icons";
import { useQueries } from "@tanstack/react-query";
import { Input, Skeleton } from "antd";
import { useMemo, useState, type KeyboardEvent, type ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ContextMenu, type ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { pageText, targetHref, type EvidenceUse } from "@caseorg/viewers/pdf/types";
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

/** A page reference short enough for the row's meta slot; section locators go on the second line. */
export const pageOf = (u: EvidenceUse) =>
  u.page_start && u.anchor_kind !== "region" && !(u.locator_label ?? "").startsWith("image")
    ? u.page_end && u.page_end !== u.page_start
      ? `pp. ${u.page_start}–${u.page_end}`
      : `p. ${u.page_start}`
    : undefined;

/** Second line of a passage row: the locator when it is not a page, then the quote. */
export const passageLine = (u: EvidenceUse) =>
  [pageOf(u) ? "" : u.locator_label ?? "", u.quote ? `“${u.quote}”` : u.anchor_kind === "region" ? "Image region" : ""]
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
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <button type="button" className="lr-hit" aria-current={current} aria-label={hitLabel} onClick={onClick}>
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>{lead}</span>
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
  onPage,
}: {
  count: number;
  page: number;
  ocrPages: number[];
  uses: EvidenceUse[];
  onPage: (p: number) => void;
}) {
  const perPage = useMemo(() => {
    const m = new Map<number, number>();
    for (const u of uses) {
      if (!u.page_start) continue;
      for (let p = u.page_start; p <= (u.page_end ?? u.page_start); p++) m.set(p, (m.get(p) ?? 0) + 1);
    }
    return m;
  }, [uses]);
  return (
    <div role="list" aria-label="Pages" onKeyDown={arrowNav} style={{ padding: "4px 0" }}>
      {Array.from({ length: count }, (_, i) => i + 1).map((p) => (
        <ListRow
          key={p}
          role="listitem"
          selected={p === page}
          title={<span className="num">Page {p}</span>}
          meta={ocrPages.includes(p) ? "OCR text" : undefined}
          trailing={
            perPage.get(p) ? (
              <span className="num muted" title={`${perPage.get(p)} linked passage(s)`}>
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
  // One row per passage (anchor), listing the allegations it is linked to.
  const passages = useMemo(() => {
    const m = new Map<number, EvidenceUse[]>();
    for (const u of uses) m.set(u.anchor_id, [...(m.get(u.anchor_id) ?? []), u]);
    return [...m.values()].sort((a, b) => (a[0].page_start ?? 0) - (b[0].page_start ?? 0) || a[0].anchor_id - b[0].anchor_id);
  }, [uses]);
  if (loading) return <Skeleton active style={{ padding: 12 }} />;
  if (!passages.length) return <div className="empty-line">{empty}</div>;
  return (
    <div role="list" aria-label="Linked passages" onKeyDown={arrowNav} style={{ padding: "4px 0" }}>
      {passages.map((group) => {
        const u = group[0];
        const row = (
          <LinkedTitleRow
            key={u.anchor_id}
            role="listitem"
            selected={anchor === u.anchor_id}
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
    <div role="list" aria-label="Outline" onKeyDown={arrowNav} style={{ padding: "4px 0" }}>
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

const MAX_FIND_PAGES = 400;

/** Find text in a paged source, using its stored page text (what citations quote). */
export function FindInPages({
  code,
  label,
  version,
  count,
  page,
  onPage,
}: {
  code: string;
  label: string;
  version: number;
  count: number;
  page: number;
  onPage: (p: number) => void;
}) {
  const [q, setQ] = useState("");
  const needle = q.trim().toLowerCase();
  const pages = Math.min(count, MAX_FIND_PAGES);
  const texts = useQueries({
    queries: Array.from({ length: pages }, (_, i) => ({
      queryKey: ["pageText", code, label, version, i + 1],
      queryFn: () => pageText(code, label, version, i + 1),
      enabled: needle.length >= 2,
      staleTime: 5 * 60_000,
    })),
  });
  const loading = needle.length >= 2 && texts.some((t) => t.isPending);
  const hits = useMemo(() => {
    if (needle.length < 2) return [];
    const out: { page: number; at: number; text: string }[] = [];
    texts.forEach((t, i) => {
      const text = t.data?.blocks.map((b) => b.text).join("\n") ?? "";
      const lower = text.toLowerCase();
      let at = lower.indexOf(needle);
      while (at >= 0 && out.length < 500) {
        out.push({ page: i + 1, at, text });
        at = lower.indexOf(needle, at + needle.length);
      }
    });
    return out;
  }, [texts, needle]);
  const pagesHit = new Set(hits.map((h) => h.page)).size;

  return (
    <div style={{ display: "flex", flexDirection: "column", minHeight: 0 }}>
      <div className="pad" style={{ display: "grid", gap: 4 }}>
        <Input.Search
          size="small"
          aria-label={`Find in ${label}`}
          placeholder="Find in this document"
          allowClear
          enterButton={<SearchOutlined aria-label="Find" />}
          onSearch={setQ}
        />
        <span className="note" style={{ margin: 0 }} aria-live="polite">
          {needle.length < 2
            ? "Searches the stored text of every page (what a citation quotes)."
            : loading
              ? "Reading page text…"
              : `${hits.length} match${hits.length === 1 ? "" : "es"} on ${pagesHit} page${pagesHit === 1 ? "" : "s"}`}
          {count > MAX_FIND_PAGES ? ` Only the first ${MAX_FIND_PAGES} pages are searched.` : ""}
        </span>
      </div>
      {hits.length > 0 && (
        <div role="list" aria-label="Matches" onKeyDown={arrowNav} style={{ paddingBottom: 8 }}>
          {hits.map((h, i) => {
            const from = Math.max(0, h.at - 40);
            const to = Math.min(h.text.length, h.at + needle.length + 60);
            return (
              <ListRow
                key={`${h.page}-${h.at}-${i}`}
                role="listitem"
                selected={h.page === page && hits.findIndex((x) => x.page === page) === i}
                title={
                  <span>
                    {from > 0 ? "…" : ""}
                    {h.text.slice(from, h.at).replace(/\s+/g, " ")}
                    <mark className="find-hit">
                      {h.text.slice(h.at, h.at + needle.length)}
                    </mark>
                    {h.text.slice(h.at + needle.length, to).replace(/\s+/g, " ")}
                    {to < h.text.length ? "…" : ""}
                  </span>
                }
                meta={<span className="mono">p. {h.page}</span>}
                onClick={() => onPage(h.page)}
              />
            );
          })}
        </div>
      )}
    </div>
  );
}
