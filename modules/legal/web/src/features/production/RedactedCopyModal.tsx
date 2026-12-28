import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, Button, Modal, Select, Space, Spin } from "antd";
import { useEffect, useRef, useState, type PointerEvent } from "react";
import { productionApi, type RedactionRectangle } from "./api";

type Point = { x: number; y: number };

function pagePoint(event: PointerEvent<HTMLDivElement>): Point {
  const bounds = event.currentTarget.getBoundingClientRect();
  return {
    x: Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width)),
    y: Math.max(0, Math.min(1, (event.clientY - bounds.top) / bounds.height)),
  };
}

function rectangleBetween(page: number, first: Point, last: Point): RedactionRectangle {
  return {
    page, x: Math.min(first.x, last.x), y: Math.min(first.y, last.y),
    width: Math.abs(first.x - last.x), height: Math.abs(first.y - last.y),
  };
}

export function RedactedCopyModal({ code, label, versions, onClose, onCreate }: {
  code: string; label: string; versions: number[]; onClose: () => void; onCreate: (version: number) => void;
}) {
  const [version, setVersion] = useState(versions.at(-1)!);
  const [page, setPage] = useState(1);
  const [rectangles, setRectangles] = useState<RedactionRectangle[]>([]);
  const [draft, setDraft] = useState<RedactionRectangle | null>(null);
  const [loadedUrl, setLoadedUrl] = useState<string>();
  const [failedUrl, setFailedUrl] = useState<string>();
  const drag = useRef<{ pointer: number; origin: Point } | null>(null);
  const preview = useQuery({
    queryKey: ["production-redaction-preview", code, label, version, page],
    queryFn: ({ signal }) => productionApi.redactionPreview(code, label, version, page, signal),
    retry: false,
    gcTime: 0,
  });
  const [image, setImage] = useState<{ blob: Blob; url: string }>();
  const blob = preview.data?.image;
  useEffect(() => {
    if (!blob) return;
    const url = URL.createObjectURL(blob);
    setImage({ blob, url });
    return () => URL.revokeObjectURL(url);
  }, [blob]);
  const imageUrl = image?.blob === blob ? image?.url : undefined;
  const create = useMutation({
    mutationFn: () => productionApi.createRedactedCopy(code, label, version, rectangles),
    onSuccess: (result) => onCreate(result.version),
  });
  const pageCount = preview.data?.pageCount;
  const pageRectangles = rectangles.map((rectangle, index) => ({ rectangle, index }))
    .filter(({ rectangle }) => rectangle.page === page);

  function cancelDrag() {
    drag.current = null;
    setDraft(null);
  }

  function beginDrag(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || drag.current || !imageUrl || loadedUrl !== imageUrl || create.isPending) return;
    const origin = pagePoint(event);
    drag.current = { pointer: event.pointerId, origin };
    event.currentTarget.setPointerCapture(event.pointerId);
    setDraft(rectangleBetween(page, origin, origin));
  }

  function updateDrag(event: PointerEvent<HTMLDivElement>, finished: boolean) {
    if (drag.current?.pointer !== event.pointerId) return;
    const rectangle = rectangleBetween(page, drag.current.origin, pagePoint(event));
    if (!finished) {
      setDraft(rectangle);
      return;
    }
    if (rectangle.width > 0 && rectangle.height > 0) setRectangles((current) => [...current, rectangle]);
    cancelDrag();
  }

  function changePage(next: number) {
    cancelDrag();
    setPage(next);
  }

  return (
    <Modal open width={860} title={`Create a redacted PDF for ${label}`}
      okText="Create redacted version" onCancel={onClose} onOk={() => create.mutate()}
      closable={!create.isPending} mask={{ closable: false }} keyboard={!create.isPending}
      cancelButtonProps={{ disabled: create.isPending }}
      okButtonProps={{ disabled: rectangles.length === 0 || draft !== null, loading: create.isPending }}>
      <p>Drag over each area to permanently remove its contents from the new PDF. Review the new version before confirming it for production.</p>
      <Space wrap>
        <Select aria-label="PDF source version" value={version} disabled={rectangles.length > 0 || draft !== null || create.isPending}
          onChange={(next) => { setVersion(next); changePage(1); }}
          options={versions.map((value) => ({ value, label: `Version ${value}` }))} />
        <Button disabled={page <= 1 || create.isPending} onClick={() => changePage(page - 1)}>Previous page</Button>
        <span aria-live="polite">Page {page}{pageCount ? ` of ${pageCount}` : ""}</span>
        <Button disabled={!pageCount || page >= pageCount || create.isPending} onClick={() => changePage(page + 1)}>Next page</Button>
        <span aria-live="polite">{rectangles.length} selected</span>
      </Space>
      {preview.isPending && <p aria-live="polite"><Spin size="small" /> Loading PDF page…</p>}
      {preview.isError && <Alert type="error" title={preview.error.message} />}
      {imageUrl && failedUrl === imageUrl && <Alert type="error" title="The PDF preview image could not be displayed." />}
      {imageUrl && (
        <div className="prd-redaction-scroll">
          <div className="prd-redaction-page" onPointerDown={beginDrag}
            onPointerMove={(event) => updateDrag(event, false)} onPointerUp={(event) => updateDrag(event, true)}
            onPointerCancel={cancelDrag} onLostPointerCapture={cancelDrag}>
            <img src={imageUrl} alt={`PDF preview, page ${page}`} draggable={false}
              onLoad={() => setLoadedUrl(imageUrl)} onError={() => setFailedUrl(imageUrl)} />
            {loadedUrl === imageUrl && [...pageRectangles.map(({ rectangle }) => rectangle), ...(draft ? [draft] : [])]
              .map(({ x, y, width, height }, index) => (
                <span aria-hidden key={index} className="prd-redaction-region"
                  style={{ left: `${x * 100}%`, top: `${y * 100}%`, width: `${width * 100}%`, height: `${height * 100}%` }} />
              ))}
          </div>
        </div>
      )}
      <Space wrap>
        {pageRectangles.map(({ index }, pageIndex) => (
          <Button key={index} size="small" disabled={create.isPending || draft !== null}
            onClick={() => setRectangles((current) => current.filter((_, i) => i !== index))}>
            Remove area {pageIndex + 1} on page {page}
          </Button>
        ))}
      </Space>
      {create.isError && <Alert type="error" title={create.error.message} />}
    </Modal>
  );
}
