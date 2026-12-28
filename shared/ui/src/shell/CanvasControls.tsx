import { ExpandOutlined, ReloadOutlined, ZoomInOutlined, ZoomOutOutlined } from "@caseorg/ui/icons";
import { Button, Tooltip } from "antd";
import type { ReactNode } from "react";
import "./canvasControls.css";

/**
 * The small control group in a canvas's corner (maps, timelines): fit, zoom and re-layout live on the canvas they
 * act on, so the screen's toolbar keeps to its main button, a view switch and a ⋯ menu. Put the canvas inside
 * `.cv-wrap` (see canvasControls.css) and this after it.
 */
export function CanvasControls({
  label,
  onFit,
  onZoomIn,
  onZoomOut,
  onRelayout,
  children,
}: {
  /** e.g. "Timeline controls". */
  label: string;
  onFit?: () => void;
  onZoomIn?: () => void;
  onZoomOut?: () => void;
  onRelayout?: () => void;
  /** Further buttons, as <CanvasButton>s. */
  children?: ReactNode;
}) {
  return (
    <div className="cv-controls" role="toolbar" aria-label={label} aria-orientation="vertical">
      {onZoomIn && <CanvasButton label="Zoom in" icon={<ZoomInOutlined />} onClick={onZoomIn} />}
      {onZoomOut && <CanvasButton label="Zoom out" icon={<ZoomOutOutlined />} onClick={onZoomOut} />}
      {onFit && <CanvasButton label="Fit to the screen" icon={<ExpandOutlined />} onClick={onFit} />}
      {onRelayout && <CanvasButton label="Lay out again" icon={<ReloadOutlined />} onClick={onRelayout} />}
      {children}
    </div>
  );
}

/** One button in <CanvasControls>: an icon with its name as the tooltip and accessible name. */
export function CanvasButton({
  label,
  icon,
  onClick,
  pressed,
  text,
}: {
  label: string;
  icon?: ReactNode;
  onClick: () => void;
  pressed?: boolean;
  /** A short visible word instead of (or beside) the icon, e.g. "↓". */
  text?: ReactNode;
}) {
  return (
    <Tooltip title={label} placement="left">
      <Button size="small" icon={icon} aria-label={label} aria-pressed={pressed} onClick={onClick}>
        {text}
      </Button>
    </Tooltip>
  );
}
