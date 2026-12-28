import {
  LeftOutlined, RightOutlined, SearchOutlined, UnorderedListOutlined, ZoomInOutlined, ZoomOutOutlined,
} from "@caseorg/ui/icons";
import { Button, InputNumber, Tooltip } from "antd";
import type { ReactNode } from "react";

export type PdfZoom = "fit" | number;
const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];

/** The reader's one toolbar: page, zoom, then Find, the page's passages and the ⋯ menu at the right. */
export function PdfToolbar({ page, pages, onPage, zoom, onZoom, onFind, passagesOpen, passagesPressed, onPassages, extra }: {
  page: number;
  pages?: number;
  onPage: (page: number) => void;
  zoom: PdfZoom;
  onZoom: (zoom: PdfZoom) => void;
  /** Opens the screen's Find; left out where the screen has none. */
  onFind?: () => void;
  passagesOpen: boolean;
  passagesPressed: boolean;
  onPassages: () => void;
  extra?: ReactNode;
}) {
  const at = zoom === "fit" ? -1 : ZOOMS.indexOf(zoom);
  return (
    <div className="pdf-reader__bar pdf-reader__bar--pages" role="toolbar" aria-label="Reader controls">
      <span className="pdf-reader__group">
        <Button type="text" icon={<LeftOutlined />} aria-label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)} />
        <InputNumber aria-label="PDF page" className="pdf-reader__page-no num" min={1} max={pages} value={page} controls={false}
          onChange={(n) => n && n >= 1 && (!pages || n <= pages) && onPage(n)} />
        <span className="pdf-reader__of num">of {pages ?? "…"}</span>
        <Button type="text" icon={<RightOutlined />} aria-label="Next page" disabled={!!pages && page >= pages} onClick={() => onPage(page + 1)} />
      </span>
      <span className="pdf-reader__sep" aria-hidden />
      <span className="pdf-reader__group">
        <Button type="text" icon={<ZoomOutOutlined />} aria-label="Zoom out" disabled={at === 0}
          onClick={() => onZoom(at <= 0 ? ZOOMS[1] : ZOOMS[at - 1])} />
        <Button type="text" className="pdf-reader__zoom num" aria-label="Fit page to width" title="Fit page to width" onClick={() => onZoom("fit")}>
          {zoom === "fit" ? "Fit width" : `${Math.round(zoom * 100)}%`}
        </Button>
        <Button type="text" icon={<ZoomInOutlined />} aria-label="Zoom in" disabled={at === ZOOMS.length - 1}
          onClick={() => onZoom(at < 0 ? ZOOMS[3] : ZOOMS[at + 1])} />
      </span>
      <span className="pdf-reader__end">
        {onFind && <Button type="text" icon={<SearchOutlined />} aria-label="Find" title="Find" onClick={onFind}><span className="pdf-reader__word">Find</span></Button>}
        <Tooltip title="Choose a passage from the stored text lines (keyboard friendly)">
          <Button type={passagesPressed ? "default" : "text"} icon={<UnorderedListOutlined />} aria-label="Passages on this page"
            aria-expanded={passagesOpen} onClick={onPassages}>
            <span className="pdf-reader__word">Passages</span>
          </Button>
        </Tooltip>
        {extra}
      </span>
    </div>
  );
}
