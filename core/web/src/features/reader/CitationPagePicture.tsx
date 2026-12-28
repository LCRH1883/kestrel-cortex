import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { Alert, Button } from "antd";
import { useEffect, useRef, useState } from "react";
import { Document, Page } from "react-pdf";
import { fileUrl } from "@caseorg/api-client/api";
import { PDF_OPTIONS } from "@caseorg/viewers/pdf/worker";
import type { PageMark } from "./ocrCitationTypes";

export interface PictureSide {
  version: number;
  marks: PageMark[];
  /** Opens the exact copy the passage was cited on; without it the current reading copy is shown. */
  anchor?: number;
  run?: number;
}

/** The page itself with the old passage, or the place it may be now, marked on it. */
export function CitationPagePicture({ code, label, image, before, after }: {
  code: string;
  label: string;
  image: boolean;
  before: PictureSide;
  after: PictureSide;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [side, setSide] = useState<"before" | "after">("before");
  const [attempt, setAttempt] = useState(0);
  const [failed, setFailed] = useState(false);
  const shown = side === "after" && after.marks.length > 0 ? after : before;
  const current = shown === after ? "after" : "before";
  const page = shown.marks[0]?.page ?? 1;
  const rects = shown.marks.filter((m) => m.page === page).flatMap((m) => m.rects);

  useEffect(() => {
    const element = box.current;
    if (!element) return;
    const resize = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    resize.observe(element);
    return () => resize.disconnect();
  }, []);
  useEffect(() => setFailed(false), [current, page]);

  function centre() {
    const viewport = box.current;
    if (!viewport || !rects.length) return;
    const middle = (Math.min(...rects.map((r) => r[1])) + Math.max(...rects.map((r) => r[3]))) / 2;
    viewport.scrollTop = middle * viewport.scrollHeight - viewport.clientHeight / 2;
  }

  const src = image
    ? fileUrl(code, label, shown.version, "original")
    : fileUrl(code, label, shown.version, "reading") + (shown.anchor ? `&anchor=${shown.anchor}` : `&rev=${shown.run ?? 0}`);
  const overlay = (
    <svg className="reader-review-overlay" viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true">
      {rects.map(([x0, top, x1, bottom], i) => <rect key={i} x={x0} y={top} width={x1 - x0} height={bottom - top} />)}
    </svg>
  );
  const name = current === "before" ? "Original passage" : "Current reading";
  return (
    <div className="reader-citation-picture">
      <div className="reader-citation-picture-bar">
        {after.marks.length > 0
          ? <PickMenu label="Passage shown on the page" hideLabel outlined value={current} onChange={setSide}
              options={[{ value: "before", label: "Original passage" }, { value: "after", label: "Current reading" }]} />
          : <span>Original passage</span>}
        <span className="reader-citation-meta">{image ? "Image" : `Page ${page}`} · version {shown.version}</span>
      </div>
      <div className="reader-review-viewport" ref={box} tabIndex={0} role="region"
        aria-label={`${name}, ${image ? "image" : `page ${page}`}`}>
        {failed ? (
          <Alert type="warning" title="The page could not be shown."
            action={<Button size="small" onClick={() => { setFailed(false); setAttempt((n) => n + 1); }}>Retry</Button>} />
        ) : image ? (
          <div style={{ position: "relative" }}>
            <img key={`${src}:${attempt}`} src={src} alt={`${label} original image`} style={{ display: "block", width: "100%" }}
              onLoad={centre} onError={() => setFailed(true)} />
            {overlay}
          </div>
        ) : (
          <Document key={`${src}:${attempt}`} file={src} options={PDF_OPTIONS} suspense={false} error={null}
            loading="Loading the page…" onLoadError={() => setFailed(true)}>
            {width > 0 && <Page key={page} pageNumber={page} width={width} suspense={false} renderAnnotationLayer={false}
              renderTextLayer={false} error={null} onLoadError={() => setFailed(true)}
              onRenderError={() => setFailed(true)} onRenderSuccess={centre}>{overlay}</Page>}
          </Document>
        )}
      </div>
    </div>
  );
}
