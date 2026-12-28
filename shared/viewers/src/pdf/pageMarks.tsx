import { useMemo } from "react";
import { wordBoxes } from "./align";
import type { SourceComment } from "./comments";
import { groupMods, groupUses, PassageMarker, type PassageGroup } from "./passageMarks";
import type { Anchor, EvidenceUse, PageText, Rect } from "./types";

interface Highlight { key: string; rect: Rect; cls: string; title: string }
interface Marker { key: string; x: number; y: number; h: number; groups: PassageGroup[] }
interface CommentMark { key: string; rect: Rect; comment: SourceComment; isBlue: boolean }

/** What to draw over one page: linked passages, the opened passage, the selection being made, and comments. */
export function usePageMarks({ uses, comments, page, anchorId, defaultClaim, focus, pending, block, readingId, readingLine }: {
  uses?: EvidenceUse[];
  comments: SourceComment[];
  page: number;
  anchorId?: number;
  defaultClaim?: string;
  focus?: Anchor;
  pending: { start: number; end: number } | null;
  block?: PageText["blocks"][number];
  readingId?: number;
  readingLine?: number;
}) {
  const groups = useMemo(() => groupUses(uses, defaultClaim), [uses, defaultClaim]);

  const highlights = useMemo(() => {
    const out: { key: string; rect: Rect; cls: string; title: string }[] = [];
    // One set of boxes per passage, however many claims it is linked to; and a box several
    // passages share is drawn once (stacked tints would darken the text), current claim first.
    const seen = new Map<string, number>();
    for (const g of [...groups].sort((a, b) => Number(b.linked) - Number(a.linked))) {
      if (g.uses.some((u) => u.anchor_id === anchorId)) continue;
      const cls = groupMods(g).map((m) => `pdf-hl--${m}`).join(" ");
      g.lead.segments
        .filter((s) => s.page === page)
        .forEach((s, si) =>
          s.rects.forEach((r, ri) => {
            const k = r.map((n) => n.toFixed(4)).join(",");
            const at = seen.get(k);
            if (at != null) {
              out[at] = { ...out[at], title: `${out[at].title}\n${g.title}` };
              return;
            }
            seen.set(k, out.length);
            out.push({ key: `a${g.anchorId}-${si}-${ri}`, rect: r, cls, title: g.title });
          }),
        );
    }
    // A passage that no longer matches its stored text is never drawn (no near-match highlighting).
    if (focus && focus.alignment?.status !== "unresolved") {
      focus.segments
        .filter((s) => s.page === page)
        .forEach((s, si) =>
          s.rects.forEach((r, ri) =>
            out.push({ key: `f${si}-${ri}`, rect: r, cls: "pdf-hl--focus", title: "Opened passage" }),
          ),
        );
    }
    if (readingId && readingLine && block?.words) {
      const lines = block.text.split("\n", readingLine);
      if (lines.length === readingLine) {
        const length = Array.from(lines.pop() ?? "").length;
        const start = lines.reduce((offset, line) => offset + Array.from(line).length + 1, 0);
        wordBoxes(block.words, start, start + length).forEach((r, i) =>
          out.push({ key: `reading${i}`, rect: r, cls: "pdf-hl--focus", title: "Compared line" }),
        );
      }
    }
    if (pending && block?.words) {
      wordBoxes(block.words, pending.start, pending.end).forEach((r, i) =>
        out.push({ key: `p${i}`, rect: r, cls: "pdf-hl--pending", title: "Selected passage" }),
      );
    }
    return out;
  }, [groups, focus, pending, block, page, anchorId, readingId, readingLine]);

  // One margin marker per line where passages start: the direction glyph for the current
  // claim, a plain tick for other claims, and a count when several links meet there.
  const markers = useMemo(() => {
    const starts: { x: number; y: number; h: number; g: PassageGroup }[] = [];
    for (const g of groups) {
      const rects = g.lead.segments.filter((s) => s.page === page).flatMap((s) => s.rects);
      if (!rects.length) continue;
      const first = rects.reduce((a, r) => (r[1] < a[1] ? r : a));
      starts.push({ x: Math.min(...rects.map((r) => r[0])), y: first[1], h: first[3] - first[1], g });
    }
    starts.sort((a, b) => a.y - b.y);
    const out: { key: string; x: number; y: number; h: number; groups: PassageGroup[] }[] = [];
    for (const s of starts) {
      const last = out[out.length - 1];
      if (last && Math.abs(s.y - last.y) < Math.max(last.h / 2, 0.004)) {
        last.groups.push(s.g);
        last.x = Math.min(last.x, s.x);
      } else {
        out.push({ key: `m${s.g.anchorId}`, x: s.x, y: s.y, h: s.h, groups: [s.g] });
      }
    }
    return out;
  }, [groups, page]);

  const commentHighlights = useMemo(() => {
    const out: { key: string; rect: Rect; comment: SourceComment; isBlue: boolean }[] = [];
    for (const c of comments) {
      const isBlue = c.category === "question" || c.category === "followup";
      c.anchor.segments
        .filter((s) => s.page === page)
        .forEach((s, si) =>
          s.rects.forEach((r, ri) =>
            out.push({
              key: `c${c.id}-${si}-${ri}`,
              rect: r,
              comment: c,
              isBlue,
            }),
          ),
        );
    }
    return out;
  }, [comments, page]);

  return { groups, highlights, markers, commentHighlights };
}

const place = (r: Rect) => ({
  left: `${r[0] * 100}%`, top: `${r[1] * 100}%`, width: `${(r[2] - r[0]) * 100}%`, height: `${(r[3] - r[1]) * 100}%`,
});

/** The marks themselves, over the page. */
export function PageMarks({ highlights, comments, markers, onSelectComment }: {
  highlights: Highlight[]; comments: CommentMark[]; markers: Marker[]; onSelectComment?: (comment: SourceComment) => void;
}) {
  return (
    <div className="pdf-hl-layer" aria-hidden>
      {highlights.map((h) => (
        <div
          key={h.key}
          className={`pdf-hl ${h.cls}`}
          title={h.title}
          style={place(h.rect)}
        />
      ))}
      {comments.map((ch) => (
        <div
          key={ch.key}
          role="button"
          tabIndex={-1}
          className={`pdf-hl pdf-hl--comment${ch.isBlue ? " pdf-hl--question" : ""}${ch.comment.resolved ? " pdf-hl--resolved" : ""}`}
          title={`${ch.comment.category_label}: ${ch.comment.body}`}
          onClick={(e) => {
            e.stopPropagation();
            onSelectComment?.(ch.comment);
            window.dispatchEvent(new CustomEvent("reader:select-comment", { detail: ch.comment }));
          }}
          style={place(ch.rect)}
        />
      ))}
      {markers.map((m) => (
        <PassageMarker
          key={m.key}
          groups={m.groups}
          className="pdf-mark"
          style={{
            left: `max(2px, calc(${m.x * 100}% - 30px))`,
            top: `${(m.y + Math.min(m.h, 0.02) / 2) * 100}%`,
          }}
        />
      ))}
    </div>
  );
}
