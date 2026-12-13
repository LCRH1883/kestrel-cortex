import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Modal, Spin } from "antd";
import { useState } from "react";
import { pageText } from "@caseorg/viewers/pdf/types";
import { previewLayout } from "./layoutPreview";

interface PageRef {
  code: string;
  label: string;
  version: number;
  page: number;
  runId: number;
}

const unavailable = {
  sparse: "The text is sparse or garbled. Check the original page or use Run OCR.",
  complex: "This page is too large for the layout preview.",
  geometry: "The stored text does not have reliable word positions.",
  unclear: "No single, clear two-column region was found. Tables and more complex layouts need manual review.",
};

export function PdfLayoutPreview(props: PageRef) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button size="small" onClick={() => setOpen(true)}>Compare page layout</Button>
      {open && <LayoutDialog {...props} close={() => setOpen(false)} />}
    </>
  );
}

function LayoutDialog({ code, label, version, page, runId, close }: PageRef & { close: () => void }) {
  const comparison = useQuery({
    queryKey: ["pdf-layout-preview", code, label, version, page, runId],
    queryFn: async ({ signal }) => {
      const data = await pageText(code, label, version, page, undefined, { signal, cache: "no-store" });
      if (data.historical || data.run?.id !== runId || data.run.status !== "ready") {
        throw new Error("The reading changed. Reopen the PDF to compare the current reading.");
      }
      const [block] = data.blocks;
      if (data.blocks.length > 1 || (block && block.page !== page)) {
        throw new Error("Could not identify one stored reading for this page.");
      }
      const current = block?.text ?? "";
      return { preview: previewLayout(current, block?.words ?? null), current, origin: block?.origin };
    },
    retry: false,
    gcTime: 0,
  });
  const data = comparison.isFetching || comparison.isError ? undefined : comparison.data;
  const candidate = data?.preview.status === "candidate" ? data.preview : undefined;
  return (
    <Modal open title={`Compare layout · page ${page}`} width={820} onCancel={close}
      footer={<Button onClick={close}>Close</Button>}>
      <p className="muted">Preview only. No text, reading or citation is changed.</p>
      {comparison.isFetching && <Spin aria-label="Loading stored page text" />}
      {comparison.isError && <Alert type="warning" title={comparison.error.message} />}
      {data && !candidate && data.preview.status !== "candidate" && (
        <Alert type="info" title={unavailable[data.preview.status]} />
      )}
      {candidate && data && (
        <>
          <figure className="reader-layout-map">
            <svg viewBox="0 0 100 100" role="img" aria-label="Relative page positions of the two columns">
              {candidate.columns.map(([left, top, right, bottom], i) => (
                <g key={i}>
                  <rect x={left * 100} y={top * 100} width={(right - left) * 100} height={(bottom - top) * 100} />
                  <text x={(left + right) * 50} y={(top + bottom) * 50} dy=".35em" textAnchor="middle">{i + 1}</text>
                </g>
              ))}
            </svg>
            <figcaption>
              Suggested order: 1, then 2. Text outside these boxes stays in place.
              Check tables and irregular layouts against the PDF.
            </figcaption>
          </figure>
          <div className="reader-layout-text">
            <section>
              <h3>Stored text{data.origin === "ocr" ? " (OCR)" : ""}</h3>
              <pre>{data.current}</pre>
            </section>
            <section>
              <h3>Suggested two-column order</h3>
              <pre>{candidate.text}</pre>
            </section>
          </div>
        </>
      )}
    </Modal>
  );
}
