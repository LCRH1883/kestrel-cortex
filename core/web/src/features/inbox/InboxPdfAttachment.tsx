import { ZoomInOutlined, ZoomOutOutlined } from "@ant-design/icons";
import { Button, Space } from "antd";
import { useEffect, useRef, useState } from "react";
import { Document, Page } from "react-pdf";
import { PDF_OPTIONS } from "@caseorg/viewers/pdf/worker";

// Passive previews open as the selection changes. Request only the ranges for the visible page.
const PREVIEW_OPTIONS = { ...PDF_OPTIONS, disableAutoFetch: true, disableStream: true };

export default function InboxPdfAttachment({ file, passive = false }: { file: string; passive?: boolean }) {
  return <PdfAttachment key={file} file={file} passive={passive} />;
}

function PdfAttachment({ file, passive }: { file: string; passive: boolean }) {
  const container = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(0);
  const [zoom, setZoom] = useState(1);
  const [attempt, setAttempt] = useState(0);
  const [locked, setLocked] = useState(false);

  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const resize = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    resize.observe(element);
    return () => resize.disconnect();
  }, []);

  function goToPage(next: number) {
    container.current?.scrollTo(0, 0);
    setPage(next);
  }

  const error = (
    <span role="status">
      {passive ? "PDF preview unavailable." : "This PDF could not be previewed. Use Download to open the original."}{" "}
      <Button size="small" onClick={() => setAttempt((n) => n + 1)}>Retry</Button>
    </span>
  );
  if (locked) return <div role="status" className="muted">Password protected. Open the PDF to enter the password.</div>;
  return (
    <div ref={container} className="inbox-pdf" tabIndex={passive ? 0 : undefined}
      role={passive ? "region" : undefined} aria-label={passive ? "PDF preview" : undefined}>
      {(pages > 1 || (passive && pages === 1)) && (
        <Space size={passive ? 4 : 8} className="inbox-read-actions">
          {pages > 1 && <Space size={passive ? 4 : 8}>
            <Button size="small" disabled={page === 1} onClick={() => goToPage(page - 1)}>Previous</Button>
            <span className="num" aria-live="polite">{page} / {pages}</span>
            <Button size="small" disabled={page === pages} onClick={() => goToPage(page + 1)}>Next</Button>
          </Space>}
          {passive && <Space size={2}>
            <Button size="small" type="text" icon={<ZoomOutOutlined />} aria-label="Zoom out"
              disabled={zoom === 1} onClick={() => setZoom(zoom - 0.5)} />
            <Button size="small" type="text" aria-label="Fit page to width" onClick={() => {
              setZoom(1);
              container.current?.scrollTo(0, 0);
            }}>{zoom === 1 ? "Fit" : `${zoom * 100}%`}</Button>
            <Button size="small" type="text" icon={<ZoomInOutlined />} aria-label="Zoom in"
              disabled={zoom === 3} onClick={() => setZoom(zoom + 0.5)} />
          </Space>}
        </Space>
      )}
      <Document key={attempt} file={file} options={passive ? PREVIEW_OPTIONS : PDF_OPTIONS} onLoadSuccess={({ numPages }) => setPages(numPages)}
        suspense={false} onPassword={passive ? (cancel) => { setLocked(true); cancel(null); } : undefined}
        loading="Loading PDF…" error={error}>
        {width > 0 && <Page key={page} suspense={false} error={error} pageNumber={page}
          width={Math.round(width * zoom)} renderAnnotationLayer={false} renderTextLayer={false} />}
      </Document>
    </div>
  );
}
