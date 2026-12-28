import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { Typography } from "antd";
import { createElement, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import type { EvidenceUse } from "../pdf/types";
import type { TextFocus } from "./readerPins";
import { BlockTextPane, type PaneSelection } from "./BlockTextPane";
import { sameText, storedOffsetFromRendered } from "./offsets";
import { PassageBar } from "./PassageBar";
import type { ReaderModel, SectionBlock } from "./types";
import "./source.css";

interface Props {
  code: string;
  model: ReaderModel;
  focus?: TextFocus;
  uses?: EvidenceUse[];
  defaultClaim?: string;
}

const LINE_TAGS = ["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "td", "th", "pre"] as const;

/**
 * Markdown: the decoded source (line numbers) beside a rendered preview with raw
 * HTML shown as inert text (no rehype-raw) and images replaced by a placeholder
 * (nothing is fetched). Selecting in the rendered preview maps to the stored
 * block by source line, then by non-space characters; "Reading text" offers the
 * stored blocks verbatim.
 */
export function MarkdownViewer({ code, model, focus, uses, defaultClaim }: Props) {
  const [mode, setMode] = useState<"rendered" | "text">(typeof focus?.id === "string" ? "text" : "rendered");
  const [sel, setSel] = useState<PaneSelection | null>(null);
  const [error, setError] = useState<string | null>(null);
  const renderedRef = useRef<HTMLDivElement>(null);
  const sourceRef = useRef<HTMLDivElement>(null);
  const byKey = useMemo(() => new Map(model.blocks.map((b) => [b.key, b])), [model.blocks]);
  const byId = useMemo(() => new Map(model.blocks.map((b) => [b.id, b])), [model.blocks]);
  const onSelect = useCallback((s: PaneSelection | null, err?: string) => {
    setSel(s);
    setError(err ?? null);
  }, []);

  const unresolved = focus?.alignment?.status === "unresolved";
  const focusLines = useMemo(() => {
    const lines = new Set<number>();
    for (const s of focus?.segments ?? []) {
      const b = s.block_id != null ? byId.get(s.block_id) : undefined;
      if (b?.line_start) for (let n = b.line_start; n <= (b.line_end ?? b.line_start); n++) lines.add(n);
    }
    return lines;
  }, [focus, byId]);
  const focusStartLines = useMemo(() => {
    const out = new Set<number>();
    for (const s of focus?.segments ?? []) {
      const b = s.block_id != null ? byId.get(s.block_id) : undefined;
      if (b?.line_start) out.add(b.line_start);
    }
    return out;
  }, [focus, byId]);

  const components = useMemo<Components>(() => {
    const out: Components = {
      img: ({ src, alt }) => {
        const url = typeof src === "string" ? src : "";
        if (url.startsWith("data:image/")) return <img src={url} alt={alt ?? ""} style={{ maxWidth: "100%" }} />;
        return (
          <span
            className="src-omitted"
            data-label={`[external image not loaded${alt ? `: ${alt}` : ""}]`}
            title={url ? `Not fetched: ${url}` : undefined}
            role="img"
            aria-label={`External image not loaded${alt ? `: ${alt}` : ""}`}
          />
        );
      },
      a: ({ href, children }) => (
        <span style={{ textDecoration: "underline dotted" }} title={href ? `Link (not followed): ${href}` : undefined}>
          {children}
        </span>
      ),
    };
    for (const tag of LINE_TAGS) {
      (out as Record<string, unknown>)[tag] = ({
        node,
        children,
        ...rest
      }: {
        node?: { position?: { start: { line: number } } };
        children?: ReactNode;
      }) => {
        const line = node?.position?.start.line;
        const focused = line != null && focusStartLines.has(line);
        return createElement(
          tag,
          { ...rest, "data-line": line, "data-focus": focused ? (unresolved ? "unresolved" : "1") : undefined },
          children,
        );
      };
    }
    return out;
  }, [focusStartLines, unresolved]);

  // Map selections in the rendered pane to stored blocks.
  useEffect(() => {
    if (mode !== "rendered") return;
    let timer: number | undefined;
    function check() {
      const root = renderedRef.current;
      const s = window.getSelection();
      if (!root || !s || s.isCollapsed || !s.rangeCount) return;
      const range = s.getRangeAt(0);
      if (!root.contains(range.startContainer) || !root.contains(range.endContainer)) return;
      if (!model.citable) {
        onSelect(null, "This text is not ready for citing yet (processing has not finished).");
        return;
      }
      const result = mapRendered(range, root, byKey);
      if ("error" in result) onSelect(null, result.error);
      else
        onSelect({
          pending: {
            key: JSON.stringify(result.segments),
            preview: result.preview,
            body:
              result.segments.length === 1
                ? { label: model.label, version: model.version, ...result.segments[0] }
                : { label: model.label, version: model.version, segments: result.segments },
          },
          ranges: result.ranges,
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
  }, [mode, byKey, model.citable, model.label, model.version, onSelect]);

  // Bring the linked passage into view in both panes.
  const scrolled = useRef<string | null>(null);
  useEffect(() => {
    if (!focus) {
      scrolled.current = null;
      return;
    }
    const key = `${focus.id}:${mode}`;
    if (scrolled.current === key) return;
    const first = [...focusLines][0];
    if (first == null) return;
    sourceRef.current?.querySelector(`[data-n="${first}"]`)?.scrollIntoView({ block: "center" });
    renderedRef.current?.querySelector(`[data-line="${first}"]`)?.scrollIntoView({ block: "center" });
    scrolled.current = key;
  }, [focus, focusLines, mode]);

  const lines = useMemo(() => (model.source?.text ?? "").split("\n"), [model.source?.text]);
  if (lines.length && lines[lines.length - 1] === "") lines.pop();

  return (
    <div className="src-viewer">
      <PassageBar
        code={code}
        runId={model.run?.id}
        earlierGeneration={model.historical ? model.run?.generation : undefined}
        defaultClaim={defaultClaim}
        pending={sel?.pending ?? null}
        error={error}
        onClear={() => {
          setSel(null);
          setError(null);
          window.getSelection()?.removeAllRanges();
        }}
        hint={<>Select text in <strong>{mode === "text" ? "Reading text" : "Rendered"}</strong> to link it to a claim or copy a citation.</>}
      />
      <div className="src-split">
        <section className="src-pane" aria-label="Markdown source">
          <div className="src-pane__head">
            <span>Source</span>
            {model.source && (
              <span className="mono">
                {model.source.encoding} · {model.source.line_endings.toUpperCase()}
              </span>
            )}
            {model.source?.truncated && <Typography.Text type="warning">Showing the first 2 MB</Typography.Text>}
          </div>
          <div className="src-pane__body" ref={sourceRef}>
            <pre className="md-source">
              {lines.map((l, i) => (
                <span
                  key={i}
                  data-n={i + 1}
                  className={`md-source__line${focusLines.has(i + 1) ? " md-source__line--focus" : ""}`}
                >
                  {l || " "}
                </span>
              ))}
            </pre>
          </div>
        </section>
        <section className="src-pane" aria-label="Rendered Markdown">
          <div className="src-pane__head md-view-controls">
            <PickMenu
              label="View as"
              value={mode}
              onChange={(v) => {
                setMode(v);
                onSelect(null);
              }}
              options={[
                { value: "rendered", label: "Rendered" },
                { value: "text", label: "Reading text" },
              ]}
            />
            {mode === "rendered" && <span>Raw HTML shown as text · images not loaded</span>}
          </div>
          <div className="src-pane__body">
            {mode === "rendered" ? (
              <div className="md-rendered" ref={renderedRef}>
                <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
                  {model.source?.text ?? ""}
                </ReactMarkdown>
              </div>
            ) : (
              <BlockTextPane
                code={code}
                label={model.label}
                version={model.version}
                blocks={model.blocks}
                uses={uses}
                focus={focus}
                currentClaim={defaultClaim}
                citable={model.citable}
                onSelect={onSelect}
                ariaLabel="Reading text of the Markdown file"
              />
            )}
          </div>
        </section>
      </div>
    </div>
  );
}

type Mapped =
  | {
      segments: { block: string; start: number; end: number }[];
      ranges: PaneSelection["ranges"];
      preview: string;
    }
  | { error: string };

const NO_MATCH = "This selection could not be matched to the stored text. Use “Reading text” to choose it exactly.";

function keyFor(el: HTMLElement): string {
  const line = el.dataset.line;
  if (el instanceof HTMLTableCellElement) return `L${line}.c${el.cellIndex + 1}`;
  return `L${line}`;
}

function lineEl(node: Node, root: HTMLElement): HTMLElement | null {
  const el = node.nodeType === Node.ELEMENT_NODE ? (node as Element) : node.parentElement;
  const hit = el?.closest("[data-line]") as HTMLElement | null;
  return hit && root.contains(hit) ? hit : null;
}

function mapRendered(range: Range, root: HTMLElement, byKey: Map<string, SectionBlock>): Mapped {
  const startEl = lineEl(range.startContainer, root);
  const endEl = lineEl(range.endContainer, root);
  if (!startEl || !endEl) return { error: NO_MATCH };
  // Leaf blocks only (a loose list item contains its paragraphs).
  const all = Array.from(root.querySelectorAll<HTMLElement>("[data-line]")).filter(
    (el) => el === startEl || el === endEl || !el.querySelector("[data-line]"),
  );
  const i0 = all.indexOf(startEl);
  const i1 = all.indexOf(endEl);
  if (i0 < 0 || i1 < i0) return { error: NO_MATCH };
  const segments: { block: string; start: number; end: number }[] = [];
  const ranges: PaneSelection["ranges"] = [];
  const previews: string[] = [];
  for (let i = i0; i <= i1; i++) {
    const el = all[i];
    const block = byKey.get(keyFor(el));
    if (!block) {
      if (i !== i0 && i !== i1) continue; // e.g. an image-only paragraph has no stored text
      return { error: NO_MATCH };
    }
    const pre = document.createRange();
    pre.selectNodeContents(el);
    const full = pre.toString();
    let startText = "";
    let endText = full;
    if (i === i0) {
      pre.setEnd(range.startContainer, range.startOffset);
      startText = pre.toString();
    }
    if (i === i1) {
      const r2 = document.createRange();
      r2.selectNodeContents(el);
      r2.setEnd(range.endContainer, range.endOffset);
      endText = r2.toString();
    }
    const s = storedOffsetFromRendered(block.text, startText, false);
    const e = storedOffsetFromRendered(block.text, endText, true);
    if (s == null || e == null) return { error: NO_MATCH };
    if (e <= s) continue;
    const selected = endText.slice(startText.length);
    if (!sameText(block.text, s, e, selected)) return { error: NO_MATCH };
    segments.push({ block: block.key, start: s, end: e });
    ranges.push({ blockId: block.id, start: s, end: e });
    previews.push(Array.from(block.text).slice(s, e).join(""));
  }
  if (!segments.length) return { error: NO_MATCH };
  return { segments, ranges, preview: previews.join(" … ").trim() };
}
