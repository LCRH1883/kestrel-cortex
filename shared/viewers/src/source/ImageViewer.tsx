import { BorderOutlined, CheckOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Button, Input, InputNumber, Space, Tooltip, Typography } from "antd";
import { useCallback, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { fileUrl } from "@caseorg/api-client/api";
import { wordBoxes } from "../pdf/align";
import { groupMods, groupUses } from "../pdf/passageMarks";
import { pageText, type Anchor, type EvidenceUse, type Rect } from "../pdf/types";
import { BlockTextPane, type PaneBlock, type PaneSelection } from "./BlockTextPane";
import { PassageBar } from "./PassageBar";
import type { ReaderModel, SectionPending } from "./types";
import "../pdf/pdf.css";
import "./source.css";

interface Props {
  code: string;
  model: ReaderModel;
  focus?: Anchor;
  uses?: EvidenceUse[];
  defaultClaim?: string;
}

const OCR_SEGMENT = () => ({ page: 1 });

/**
 * Image: the captured original with drag-to-select regions (normalized 0..1,
 * top-left, on the displayed image) and its OCR text, whose word boxes come
 * from a reading copy made at the image's exact size, so they line up.
 */
export function ImageViewer({ code, model, focus, uses, defaultClaim }: Props) {
  const label = model.label;
  const v = model.version;
  const text = useQuery({
    queryKey: ["pageText", code, label, v, 1],
    queryFn: () => pageText(code, label, v, 1),
  });
  const block = text.data?.blocks[0];
  const runId = text.data?.run?.id;
  const [drawing, setDrawing] = useState(false);
  const [draft, setDraft] = useState<Rect | null>(null);
  const [description, setDescription] = useState("");
  const [pending, setPending] = useState<SectionPending | null>(null);
  const [textSel, setTextSel] = useState<PaneSelection | null>(null);
  const [error, setError] = useState<string | null>(null);
  const stage = useRef<HTMLDivElement>(null);
  const origin = useRef<[number, number] | null>(null);

  const onTextSelect = useCallback((s: PaneSelection | null, err?: string) => {
    setTextSel(s);
    setPending(s && runId ? { ...s.pending, body: { ...s.pending.body, run_id: runId } } : null);
    setError(err ?? null);
    if (s) setDraft(null);
  }, [runId]);

  function point(e: PointerEvent): [number, number] {
    const box = stage.current!.getBoundingClientRect();
    const clamp = (n: number) => Math.min(1, Math.max(0, n));
    return [clamp((e.clientX - box.left) / box.width), clamp((e.clientY - box.top) / box.height)];
  }

  function down(e: PointerEvent) {
    if (!drawing) return;
    e.preventDefault();
    (e.target as Element).setPointerCapture?.(e.pointerId);
    origin.current = point(e);
    setDraft(null);
    setPending(null);
  }
  function move(e: PointerEvent) {
    if (!drawing || !origin.current) return;
    const [x, y] = point(e);
    const [ox, oy] = origin.current;
    setDraft([Math.min(x, ox), Math.min(y, oy), Math.max(x, ox), Math.max(y, oy)]);
  }
  function up() {
    origin.current = null;
    if (draft && (draft[2] - draft[0] < 0.005 || draft[3] - draft[1] < 0.005)) setDraft(null);
  }

  function setRegionBox(leftPct: number, topPct: number, widthPct: number, heightPct: number) {
    const clamp = (n: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, n));
    const w = clamp(widthPct, 1, 100);
    const h = clamp(heightPct, 1, 100);
    const x1 = clamp(leftPct, 0, 100 - w);
    const y1 = clamp(topPct, 0, 100 - h);
    setDraft([x1 / 100, y1 / 100, (x1 + w) / 100, (y1 + h) / 100]);
  }

  function onStageKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (!drawing) return;
    if (e.key === "Escape") {
      e.preventDefault();
      setDrawing(false);
      setDraft(null);
      return;
    }
    if (!draft) {
      if (e.key === "Enter" || e.key === " " || e.key.startsWith("Arrow")) {
        e.preventDefault();
        setDraft([0.2, 0.2, 0.6, 0.6]);
      }
      return;
    }
    if (!e.key.startsWith("Arrow")) return;
    e.preventDefault();
    const step = e.altKey ? 0.5 : 2;
    const x1 = draft[0] * 100;
    const y1 = draft[1] * 100;
    const w = (draft[2] - draft[0]) * 100;
    const h = (draft[3] - draft[1]) * 100;
    if (e.shiftKey) {
      if (e.key === "ArrowRight") setRegionBox(x1, y1, w + step, h);
      else if (e.key === "ArrowLeft") setRegionBox(x1, y1, w - step, h);
      else if (e.key === "ArrowDown") setRegionBox(x1, y1, w, h + step);
      else if (e.key === "ArrowUp") setRegionBox(x1, y1, w, h - step);
    } else {
      if (e.key === "ArrowRight") setRegionBox(x1 + step, y1, w, h);
      else if (e.key === "ArrowLeft") setRegionBox(x1 - step, y1, w, h);
      else if (e.key === "ArrowDown") setRegionBox(x1, y1 + step, w, h);
      else if (e.key === "ArrowUp") setRegionBox(x1, y1 - step, w, h);
    }
  }

  function applyRegion() {
    if (!draft || !description.trim()) return;
    const rect = draft.map((n) => Math.round(n * 1e5) / 1e5);
    setPending({
      key: `region:${rect.join(",")}:${description.trim()}`,
      preview: `Region: ${description.trim()}`,
      body: { label, version: v, page: 1, rect, description: description.trim() },
    });
    setTextSel(null);
    setDrawing(false);
  }

  const boxes = useMemo(() => {
    const out: { key: string; rect: Rect; cls: string; title: string }[] = [];
    // A box several passages share is drawn once (stacked tints would hide the image), current claim first.
    const seen = new Set<string>();
    const groups = groupUses(uses, defaultClaim).sort((a, b) => Number(b.linked) - Number(a.linked));
    for (const g of groups) {
      if (g.uses.some((u) => u.anchor_id === focus?.id)) continue;
      const cls = groupMods(g).map((m) => `pdf-hl--${m}`).join(" ");
      g.lead.segments.forEach((s, si) =>
        s.rects.forEach((r, ri) => {
          const k = r.map((n) => n.toFixed(4)).join(",");
          if (seen.has(k)) return;
          seen.add(k);
          out.push({ key: `a${g.anchorId}-${si}-${ri}`, rect: r, cls, title: g.title });
        }),
      );
    }
    if (focus && focus.alignment?.status !== "unresolved") {
      focus.segments.forEach((s, si) =>
        s.rects.forEach((r, ri) => out.push({ key: `f${si}-${ri}`, rect: r, cls: "pdf-hl--focus", title: "Opened passage" })),
      );
    }
    if (textSel && block?.words) {
      for (const r of textSel.ranges)
        wordBoxes(block.words, r.start, r.end).forEach((b, i) =>
          out.push({ key: `p${r.start}-${i}`, rect: b, cls: "pdf-hl--pending", title: "Selected passage" }),
        );
    }
    return out;
  }, [uses, defaultClaim, focus, textSel, block]);

  const paneBlocks: PaneBlock[] = block ? [{ id: block.id, key: "page-1", type: "ocr", text: block.text }] : [];
  const facts = model.image;

  return (
    <div className="src-viewer">
      <PassageBar
        code={code}
        defaultClaim={defaultClaim}
        pending={pending}
        error={error}
        onClear={() => {
          setPending(null);
          setTextSel(null);
          setDraft(null);
          setError(null);
          window.getSelection()?.removeAllRanges();
        }}
        hint={
          <>
            Draw a region on the image (or use arrow keys / percentage inputs after clicking Select region), or select
            OCR text, to link it to a claim or copy a citation.
          </>
        }
      />
      <div className="pdf-reader__bar" role="toolbar" aria-label="Image tools">
        <Tooltip title="Drag on the image or use arrow keys / percentage inputs to mark a region">
          <Button
            size="small"
            type={drawing ? "primary" : "default"}
            icon={<BorderOutlined />}
            aria-pressed={drawing}
            onClick={() => {
              setDrawing((d) => {
                const next = !d;
                if (next) {
                  setDraft((prev) => prev ?? [0.2, 0.2, 0.6, 0.6]);
                  requestAnimationFrame(() => stage.current?.focus());
                }
                return next;
              });
            }}
          >
            {drawing ? "Drawing region…" : "Select region"}
          </Button>
        </Tooltip>
        {draft && (
          <>
            <Space size={4} wrap aria-label="Region coordinates (percent)">
              <InputNumber
                size="small"
                aria-label="Region left %"
                prefix="X"
                suffix="%"
                min={0}
                max={99}
                value={Math.round(draft[0] * 100)}
                style={{ width: 76 }}
                onChange={(v) =>
                  typeof v === "number" &&
                  setRegionBox(v, draft[1] * 100, (draft[2] - draft[0]) * 100, (draft[3] - draft[1]) * 100)
                }
              />
              <InputNumber
                size="small"
                aria-label="Region top %"
                prefix="Y"
                suffix="%"
                min={0}
                max={99}
                value={Math.round(draft[1] * 100)}
                style={{ width: 76 }}
                onChange={(v) =>
                  typeof v === "number" &&
                  setRegionBox(draft[0] * 100, v, (draft[2] - draft[0]) * 100, (draft[3] - draft[1]) * 100)
                }
              />
              <InputNumber
                size="small"
                aria-label="Region width %"
                prefix="W"
                suffix="%"
                min={1}
                max={100}
                value={Math.round((draft[2] - draft[0]) * 100)}
                style={{ width: 78 }}
                onChange={(v) =>
                  typeof v === "number" && setRegionBox(draft[0] * 100, draft[1] * 100, v, (draft[3] - draft[1]) * 100)
                }
              />
              <InputNumber
                size="small"
                aria-label="Region height %"
                prefix="H"
                suffix="%"
                min={1}
                max={100}
                value={Math.round((draft[3] - draft[1]) * 100)}
                style={{ width: 78 }}
                onChange={(v) =>
                  typeof v === "number" && setRegionBox(draft[0] * 100, draft[1] * 100, (draft[2] - draft[0]) * 100, v)
                }
              />
            </Space>
            <Space.Compact size="small" style={{ flex: "1 1 240px", maxWidth: 420 }}>
              <Input
                size="small"
                aria-label="Region description"
                placeholder="Describe what the region shows (required)"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                onPressEnter={applyRegion}
              />
              <Button size="small" icon={<CheckOutlined />} disabled={!description.trim()} onClick={applyRegion}>
                Use region
              </Button>
            </Space.Compact>
          </>
        )}
        <span style={{ flex: 1 }} />
        {facts && (
          <Typography.Text type="secondary" className="num" style={{ fontSize: 12 }}>
            {facts.display_size[0]}×{facts.display_size[1]} px{facts.dpi_assumed ? " · DPI assumed" : ""}
            {facts.exif_transposed ? " · orientation applied" : ""}
            {facts.frames > 1 ? ` · frame 1 of ${facts.frames}` : ""}
          </Typography.Text>
        )}
      </div>
      <div className="src-split">
        <section className="src-pane src-pane--picture" aria-label="Captured image">
          <div className="src-pane__head">
            <span>Original image</span>
          </div>
          <div className="src-pane__body">
            <div
              ref={stage}
              tabIndex={drawing ? 0 : -1}
              role={drawing ? "application" : undefined}
              aria-label={
                drawing
                  ? "Image region selector. Use arrow keys to move, Shift plus arrow keys to resize, Escape to cancel."
                  : undefined
              }
              className={`img-stage${drawing ? " img-stage--drawing" : ""}`}
              onPointerDown={down}
              onPointerMove={move}
              onPointerUp={up}
              onKeyDown={onStageKeyDown}
            >
              <img src={fileUrl(code, label, v, "original")} alt={`${label} original image`} draggable={false} />
              <div className="pdf-hl-layer" aria-hidden>
                {boxes.map((h) => (
                  <div
                    key={h.key}
                    className={`pdf-hl ${h.cls}`}
                    title={h.title}
                    style={pos(h.rect)}
                  />
                ))}
                {draft && <div className="img-rect img-rect--draft" style={pos(draft)} />}
              </div>
            </div>
          </div>
        </section>
        <section className="src-pane" aria-label="OCR text">
          <div className="src-pane__head">
            <span>OCR text (machine reading; check against the image)</span>
            {model.rendition && <span>· {model.rendition.kind_label}</span>}
          </div>
          <div className="src-pane__body">
            <BlockTextPane
              code={code}
              label={label}
              version={v}
              blocks={paneBlocks}
              focus={focus}
              currentClaim={defaultClaim}
              uses={uses}
              segmentFor={OCR_SEGMENT}
              citable={model.citable && !!block && !!runId && runId === model.run?.id}
              onSelect={onTextSelect}
              ariaLabel="OCR text of the image"
              emptyText="No OCR text. You can still mark a region on the image."
            />
          </div>
        </section>
      </div>
    </div>
  );
}

function pos(r: Rect) {
  return {
    left: `${r[0] * 100}%`,
    top: `${r[1] * 100}%`,
    width: `${(r[2] - r[0]) * 100}%`,
    height: `${(r[3] - r[1]) * 100}%`,
  };
}
