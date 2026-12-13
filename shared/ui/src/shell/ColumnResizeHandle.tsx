import { useRef, type KeyboardEvent, type PointerEvent } from "react";

export function ColumnResizeHandle({ label, width, min, max, defaultWidth, side = "right", className, onResize }: {
  label: string;
  width: number;
  min: number;
  max: number;
  defaultWidth: number;
  side?: "left" | "right";
  className?: string;
  onResize: (width: number, commit: boolean) => void;
}) {
  const drag = useRef<{ pointer: number; x: number; start: number; latest: number }>(null);
  const direction = side === "right" ? 1 : -1;
  const clamp = (value: number) => Math.round(Math.max(min, Math.min(max, value)));

  function endDrag(event: PointerEvent<HTMLDivElement>) {
    const current = drag.current;
    if (!current || current.pointer !== event.pointerId) return;
    drag.current = null;
    if (current.latest !== current.start) onResize(current.latest, true);
  }

  function resizeByKey(event: KeyboardEvent<HTMLDivElement>) {
    const step = event.shiftKey ? 48 : 16;
    const widths: Record<string, number> = {
      ArrowLeft: width - step * direction,
      ArrowRight: width + step * direction,
      Home: min,
      End: max,
      Enter: defaultWidth,
    };
    if (!Object.hasOwn(widths, event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    onResize(clamp(widths[event.key]), true);
  }

  return (
    <div
      role="separator"
      tabIndex={0}
      aria-orientation="vertical"
      aria-label={`Resize ${label} column`}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={width}
      title={`Drag to resize ${label} (double-click to reset)`}
      className={className}
      style={{ touchAction: "none" }}
      onPointerDown={(event) => {
        if (event.button !== 0 || drag.current) return;
        event.preventDefault();
        event.stopPropagation();
        event.currentTarget.focus({ preventScroll: true });
        event.currentTarget.setPointerCapture(event.pointerId);
        drag.current = { pointer: event.pointerId, x: event.clientX, start: width, latest: width };
      }}
      onPointerMove={(event) => {
        const current = drag.current;
        if (!current || current.pointer !== event.pointerId) return;
        const next = clamp(current.start + (event.clientX - current.x) * direction);
        if (next !== current.latest) {
          current.latest = next;
          onResize(next, false);
        }
      }}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
      onLostPointerCapture={endDrag}
      onClick={(event) => event.stopPropagation()}
      onDoubleClick={(event) => {
        event.stopPropagation();
        onResize(defaultWidth, true);
      }}
      onKeyDown={resizeByKey}
    />
  );
}
