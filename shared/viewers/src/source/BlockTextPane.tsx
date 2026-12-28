import { Empty, Typography } from "antd";
import { useEffect, useMemo, useRef } from "react";
import { groupMods, groupUses, PassageLegend, PassageMarker, type PassageGroup } from "../pdf/passageMarks";
import type { EvidenceUse } from "../pdf/types";
import type { TextFocus } from "./readerPins";
import { cpSegments, utf16OffsetIn, utf16ToCp } from "./offsets";
import type { SectionPending } from "./types";
import "../pdf/pdf.css";
import "./source.css";

export interface PaneBlock {
  id: number;
  key: string;
  type: string;
  text: string;
  heading_path?: string[];
  line_start?: number | null;
  line_end?: number | null;
}

export interface PaneSelection {
  pending: SectionPending;
  /** Code-point ranges per block, for drawing (e.g. word boxes on an image). */
  ranges: { blockId: number; start: number; end: number }[];
}

interface Props {
  label: string;
  version: number;
  blocks: PaneBlock[];
  uses?: EvidenceUse[];
  focus?: TextFocus;
  /** Local ID of the claim being read for (?claim=); its passages are drawn stronger. */
  currentClaim?: string;
  /** How a block is addressed in an anchor request; default {block: key}. */
  segmentFor?: (b: PaneBlock) => Record<string, unknown>;
  onSelect: (sel: PaneSelection | null, error?: string) => void;
  /** Rendered text is selectable only when the generation is citable. */
  citable: boolean;
  emptyText?: string;
  ariaLabel: string;
  /** Proceeding code; links the legend's claim. */
  code?: string;
}

const MAX_SEGMENTS = 50;

/**
 * Stored blocks rendered verbatim, so a DOM selection maps to exact offsets.
 * Offsets are measured in UTF-16 (what the DOM gives) and sent with
 * units="utf16"; the server converts them to code points against the same
 * stored text. Highlights are drawn from code-point offsets.
 */
export function BlockTextPane({
  label,
  version,
  blocks,
  uses,
  focus,
  currentClaim,
  segmentFor,
  onSelect,
  citable,
  emptyText,
  ariaLabel,
  code,
}: Props) {
  const root = useRef<HTMLDivElement>(null);
  const cb = useRef({ onSelect, segmentFor });
  cb.current = { onSelect, segmentFor };
  const byKey = useMemo(() => new Map(blocks.map((b) => [String(b.id), b])), [blocks]);
  const focusUnresolved = focus?.alignment?.status === "unresolved";

  const groups = useMemo(() => groupUses(uses, currentClaim), [uses, currentClaim]);

  // Margin markers sit beside the block where each passage starts.
  const markersByBlock = useMemo(() => {
    const out = new Map<number, PassageGroup[]>();
    for (const g of groups) {
      const first = g.lead.segments.find((s) => s.block_id != null)?.block_id;
      if (first == null) continue;
      const list = out.get(first) ?? [];
      list.push(g);
      out.set(first, list);
    }
    return out;
  }, [groups]);

  const marks = useMemo(() => {
    const out = new Map<number, { start: number; end: number; cls: string; title?: string }[]>();
    const add = (blockId: number | null, start: number | null, end: number | null, cls: string, title: string) => {
      if (blockId == null || start == null || end == null) return;
      const list = out.get(blockId) ?? [];
      list.push({ start, end, cls, title });
      out.set(blockId, list);
    };
    for (const g of groups) {
      if (g.uses.some((u) => u.anchor_id === focus?.id)) continue;
      const cls = groupMods(g).map((m) => `src-hl--${m}`).join(" ");
      for (const s of g.lead.segments) add(s.block_id, s.start, s.end, cls, g.title);
    }
    if (focus && !focusUnresolved) {
      for (const s of focus.segments) add(s.block_id, s.start, s.end, "src-hl--focus", "Opened passage");
    }
    return out;
  }, [groups, focus, focusUnresolved]);

  // Scroll the linked passage into view once.
  const scrolled = useRef<number | string | null>(null);
  useEffect(() => {
    if (!focus || scrolled.current === focus.id) return;
    const first = focus.segments[0]?.block_id;
    const el = first != null ? root.current?.querySelector(`[data-block-id="${first}"]`) : null;
    if (el) {
      (el.querySelector(".src-hl--focus") ?? el).scrollIntoView({ block: "center" });
      scrolled.current = focus.id;
    }
  }, [focus, blocks]);

  useEffect(() => {
    let timer: number | undefined;
    function check() {
      const { onSelect, segmentFor } = cb.current;
      const sel = window.getSelection();
      const el = root.current;
      if (!sel || sel.isCollapsed || sel.rangeCount === 0 || !el) return;
      const range = sel.getRangeAt(0);
      if (!el.contains(range.startContainer) || !el.contains(range.endContainer)) return;
      if (!citable) {
        onSelect(null, "This text is not ready for citing yet (processing has not finished).");
        return;
      }
      const startEl = closestBlock(range.startContainer);
      const endEl = closestBlock(range.endContainer);
      if (!startEl || !endEl) {
        onSelect(null, "Select text inside the passages.");
        return;
      }
      const all = Array.from(el.querySelectorAll<HTMLElement>("[data-block-id]"));
      const i0 = all.indexOf(startEl);
      const i1 = all.indexOf(endEl);
      if (i0 < 0 || i1 < i0) return;
      if (i1 - i0 + 1 > MAX_SEGMENTS) {
        onSelect(null, `A passage can span at most ${MAX_SEGMENTS} sections.`);
        return;
      }
      const segments: Record<string, unknown>[] = [];
      const ranges: PaneSelection["ranges"] = [];
      const previews: string[] = [];
      for (let i = i0; i <= i1; i++) {
        const node = all[i];
        const block = byKey.get(node.dataset.blockId!)!;
        const textEl = node.querySelector<HTMLElement>(".src-block__text")!;
        const len16 = block.text.length;
        const s16 = i === i0 ? clampedOffset(textEl, range.startContainer, range.startOffset, len16) : 0;
        const e16 = i === i1 ? clampedOffset(textEl, range.endContainer, range.endOffset, len16) : len16;
        if (e16 <= s16) continue;
        const sCp = utf16ToCp(block.text, s16);
        const eCp = utf16ToCp(block.text, e16);
        if (sCp == null || eCp == null) {
          onSelect(null, "The selection splits a character; adjust it slightly.");
          return;
        }
        segments.push({ ...(segmentFor ? segmentFor(block) : { block: block.key }), start: s16, end: e16 });
        ranges.push({ blockId: block.id, start: sCp, end: eCp });
        previews.push(block.text.slice(s16, e16));
      }
      if (!segments.length || !previews.join("").trim()) return;
      const body: Record<string, unknown> =
        segments.length === 1
          ? { label, version, units: "utf16", ...segments[0] }
          : { label, version, units: "utf16", segments };
      onSelect({
        pending: { key: JSON.stringify(segments), preview: previews.join(" … ").trim(), body },
        ranges,
      });
    }
    function onChange() {
      window.clearTimeout(timer);
      timer = window.setTimeout(check, 200);
    }
    document.addEventListener("selectionchange", onChange);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("selectionchange", onChange);
    };
  }, [byKey, citable, label, version]);

  if (!blocks.length) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={emptyText ?? "No stored text."} />;
  }

  return (
    <div ref={root} className="src-blocks" aria-label={ariaLabel}>
      {blocks.map((b) => {
        const parts = cpSegments(b.text, marks.get(b.id) ?? []);
        const focused = focus?.segments.some((s) => s.block_id === b.id);
        return (
          <div
            key={b.id}
            data-block-id={b.id}
            className={`src-block src-block--${b.type}${focused && focusUnresolved ? " src-block--unresolved" : ""}`}
            title={b.heading_path?.length ? `§ ${b.heading_path.join(" › ")}` : undefined}
          >
            {groups.length > 0 && (
              <span className="src-block__marks">
                {markersByBlock.has(b.id) && <PassageMarker groups={markersByBlock.get(b.id)!} className="src-mark" />}
              </span>
            )}
            {b.type === "sheet_row" && <span className="muted num">{b.heading_path?.join(" · ")} </span>}
            {b.line_start != null && (
              <span className="src-block__lines num" aria-hidden>
                {b.line_start === b.line_end ? b.line_start : `${b.line_start}–${b.line_end}`}
              </span>
            )}
            <span className="src-block__text">
              {parts.map((p, i) =>
                p.cls.length ? (
                  <mark key={i} className={`src-hl ${p.cls.join(" ")}`} title={p.titles.join("\n")}>
                    {p.text}
                  </mark>
                ) : (
                  <span key={i}>{p.text}</span>
                ),
              )}
            </span>
          </div>
        );
      })}
      {groups.length > 0 && (
        <PassageLegend
          className="src-legend"
          code={code}
          claim={currentClaim}
          other={groups.some((g) => !g.linked)}
          overlaps={[...markersByBlock.values()].some((l) => l.length > 1 || l[0].uses.length > 1)}
          comments={false}
        />
      )}
      {focusUnresolved && (
        <Typography.Paragraph type="warning" style={{ fontSize: 12, marginTop: 8 }}>
          The linked passage is outlined but not highlighted: {focus?.alignment?.reason}
        </Typography.Paragraph>
      )}
    </div>
  );
}

function closestBlock(node: Node): HTMLElement | null {
  const el = node.nodeType === Node.ELEMENT_NODE ? (node as Element) : node.parentElement;
  return (el?.closest("[data-block-id]") as HTMLElement | null) ?? null;
}

/** UTF-16 offset of a range boundary within one block's text element, clamped to it. */
function clampedOffset(textEl: HTMLElement, node: Node, offset: number, len16: number): number {
  if (!textEl.contains(node)) {
    // Boundary on the block wrapper (e.g. the line-number gutter): before or after the text.
    const pos = textEl.compareDocumentPosition(node);
    return pos & Node.DOCUMENT_POSITION_PRECEDING ? 0 : len16;
  }
  return Math.min(len16, utf16OffsetIn(textEl, node, offset));
}
