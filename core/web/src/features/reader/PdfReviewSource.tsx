import { Alert, Button, Space } from "antd";
import { useEffect, useRef, useState } from "react";
import { Document, Page } from "react-pdf";
import type { Rect } from "@caseorg/viewers/pdf/types";
import { PDF_OPTIONS } from "@caseorg/viewers/pdf/worker";

export type ReviewMark = { id: string; label: string } & ({ box: Rect } | { polygon: [number, number][] });

const SOURCE_OPTIONS = { ...PDF_OPTIONS, disableRange: true };

export function PdfReviewSource({ url, page, mark, onReady }: {
  url: string;
  page: number;
  mark?: ReviewMark;
  onReady: (ready: boolean) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const outline = useRef<SVGGraphicsElement | null>(null);
  const [width, setWidth] = useState(0);
  const [zoom, setZoom] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const resize = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    resize.observe(element);
    return () => resize.disconnect();
  }, []);

  function centerMark() {
    const viewport = container.current;
    const element = outline.current;
    if (!viewport || !element) return;
    const view = viewport.getBoundingClientRect();
    const { x, y, width, height } = element.getBoundingClientRect();
    viewport.scrollBy(x + width / 2 - view.x - viewport.clientWidth / 2, y + height / 2 - view.y - viewport.clientHeight / 2);
  }

  useEffect(() => {
    centerMark();
  }, [mark, zoom, width]);

  function fail() {
    setFailed(true);
    onReady(false);
  }

  return <section className="reader-review-source" aria-label={`PDF source page ${page}`}>
    <h3>Source PDF page {page}</h3>
    <Space wrap>
      <Button size="small" aria-pressed={zoom} onClick={() => setZoom((value) => !value)}>2× zoom</Button>
      <Button size="small" href={url} target="_blank" rel="noopener noreferrer">Open verified page</Button>
    </Space>
    <div className="reader-review-source-status" role="status">
      {mark ? `Highlighted: ${mark.label}` : "Select an OCR line or table cell to locate it on the page."}
    </div>
    <div className="reader-review-viewport" ref={container} tabIndex={0} aria-label="Scrollable source page">
      {failed ? (
        <Alert type="warning" title="The verified source page could not be displayed."
          action={<Button size="small" onClick={() => { setFailed(false); setAttempt((value) => value + 1); }}>Retry</Button>} />
      ) : (
        <Document key={attempt} file={url} options={SOURCE_OPTIONS} suspense={false}
          loading="Loading verified PDF page…" onLoadError={fail} error={null}
          onPassword={(cancel) => { cancel(null); fail(); }}>
          {width > 0 && <Page pageNumber={1} width={width} scale={zoom ? 2 : 1} devicePixelRatio={1}
            suspense={false} renderAnnotationLayer={false} renderTextLayer={false} error={null}
            onLoadError={fail} onRenderError={fail} onRenderSuccess={() => { onReady(true); centerMark(); }}>
            {mark && (
              <svg className="reader-review-overlay" viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true">
                {"box" in mark ? <rect ref={(node) => { outline.current = node; }}
                  x={mark.box[0]} y={mark.box[1]} width={mark.box[2] - mark.box[0]} height={mark.box[3] - mark.box[1]} />
                  : <polygon ref={(node) => { outline.current = node; }}
                    points={mark.polygon.map(([x, y]) => `${x},${y}`).join(" ")} />}
              </svg>
            )}
          </Page>}
        </Document>
      )}
    </div>
  </section>;
}
