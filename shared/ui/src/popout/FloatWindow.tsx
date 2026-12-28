import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Button } from "antd";
import { CloseOutlined, HolderOutlined, MinusOutlined, UpOutlined } from "../icons";
import { fitBox, startBox, type Box } from "./floatBox";
import "./float.css";

/** The bottom edge, where shrunk windows wait as tabs, and which window is in front. */
const Layer = createContext<{ layer: HTMLElement | null; dock: HTMLElement | null; raise: () => number }>({ layer: null, dock: null, raise: () => 0 });

export function FloatLayer({ children }: { children: ReactNode }) {
  const [layer, setLayer] = useState<HTMLElement | null>(null);
  const [dock, setDock] = useState<HTMLElement | null>(null);
  const top = useRef(0);
  const raise = useCallback(() => ++top.current, []);
  const api = useMemo(() => ({ layer, dock, raise }), [layer, dock, raise]);
  return (
    <Layer.Provider value={api}>
      {children}
      <div ref={setLayer} className="float-layer"><div ref={setDock} className="float-dock" /></div>
    </Layer.Provider>
  );
}

function kept(place: string): unknown {
  try { return JSON.parse(localStorage.getItem(place) ?? "null"); } catch { return null; }
}

/**
 * A floating window over any screen, moved by its title bar and sized by its corner. It stays open while you move
 * around the app; the screen behind keeps working. Shrunk, it waits as a tab on the bottom edge with its content still
 * mounted, so nothing typed or scrolled to is lost. Notes and popped-out items use it alike.
 */
export function FloatWindow({ label, what, place, step, width, small, onSmall, onClose, onEscape, bar, tab, buttons, front, children }: {
  /** Accessible name of the window. */
  label: string;
  /** What it holds, for its buttons: "note", "file". */
  what: string;
  /** Storage key of its place and size. */
  place: string;
  /** Moves a second or third window clear of the first. */
  step?: number;
  width?: number;
  small: boolean;
  onSmall: (small: boolean) => void;
  onClose: () => void;
  /** Escape, when nothing inside used it. Shrinks the window unless given. */
  onEscape?: (e: KeyboardEvent) => void;
  /** The title bar's content, after the grip. */
  bar: ReactNode;
  /** The shrunk tab's words. */
  tab: ReactNode;
  /** Buttons before Shrink and Close. `move` puts the window at the other side, for anyone who cannot drag. */
  buttons?: (move: { label: string; go: () => void }) => ReactNode;
  /** A new value brings the window to the front. */
  front?: number;
  children: ReactNode;
}) {
  const { layer, dock, raise } = useContext(Layer);
  const root = useRef<HTMLDivElement>(null);
  const tabButton = useRef<HTMLButtonElement>(null);
  const [box, setBox] = useState(() => startBox(kept(place), window.innerWidth, window.innerHeight, width, step));
  const [z, setZ] = useState(raise);
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  const fit = (b: Box) => fitBox(b, window.innerWidth, window.innerHeight);

  useEffect(() => setZ(raise()), [front, raise]);
  useEffect(() => {
    const resized = () => setBox(fit);
    window.addEventListener("resize", resized);
    return () => window.removeEventListener("resize", resized);
  }, []);
  // Closed, it gives the keyboard back to what opened it.
  useEffect(() => {
    const from = document.activeElement;
    return () => { if (from instanceof HTMLElement && from.isConnected && (!document.activeElement || document.activeElement === document.body)) from.focus(); };
  }, []);
  useEffect(() => {
    if (step) return; // only the first of several says where windows open
    try { localStorage.setItem(place, JSON.stringify(box)); } catch { /* not remembered */ }
  }, [box, place, step]);
  // The corner is the browser's own resize handle; remember the size it gives.
  useLayoutEffect(() => {
    const el = root.current;
    if (!el || small) return;
    const seen = new ResizeObserver(() => {
      const w = el.offsetWidth, h = el.offsetHeight;
      if (w && h) setBox((b) => (Math.abs(b.w - w) > 1 || Math.abs(b.h - h) > 1 ? { ...b, w, h } : b));
    });
    seen.observe(el);
    return () => seen.disconnect();
  }, [small]);

  function shrink(next: boolean) {
    const inside = root.current?.contains(document.activeElement) || document.activeElement === tabButton.current;
    onSmall(next);
    if (inside) requestAnimationFrame(() => (next ? tabButton.current : root.current)?.focus({ preventScroll: true }));
  }
  function grab(e: PointerEvent<HTMLElement>) {
    // A menu drawn elsewhere on the page sends its clicks here too: only the bar itself is a handle.
    const on = e.target as HTMLElement;
    if (e.button || !e.currentTarget.contains(on) || on.closest("button, a, input, [role=button]")) return;
    drag.current = { dx: e.clientX - box.x, dy: e.clientY - box.y };
    e.currentTarget.setPointerCapture(e.pointerId);
  }
  function drop() { drag.current = null; }

  const onLeft = box.x + box.w / 2 < window.innerWidth / 2;
  const move = { label: onLeft ? "Move to the right" : "Move to the left", go: () => setBox((b) => fit({ ...b, x: onLeft ? window.innerWidth : 0 })) };
  if (!layer) return null;
  return (
    <>
      {createPortal(<div ref={root} role="dialog" aria-label={label} tabIndex={-1} hidden={small} className="float"
        style={{ left: box.x, top: box.y, width: box.w, height: box.h, zIndex: z }}
        onPointerDownCapture={() => setZ(raise())}
        onKeyDown={(e) => {
          if (e.key !== "Escape" || e.nativeEvent.isComposing || !root.current?.contains(e.target as Node)) return;
          if (onEscape) return onEscape(e);
          if (e.defaultPrevented) return;
          e.preventDefault();
          shrink(true);
        }}>
        <header className="float-bar" onPointerDown={grab} onPointerUp={drop} onPointerCancel={drop}
          onPointerMove={(e) => {
            const from = drag.current;
            if (from) setBox((b) => fit({ ...b, x: e.clientX - from.dx, y: e.clientY - from.dy }));
          }}
          onDoubleClick={(e) => { if (e.currentTarget.contains(e.target as Node) && !(e.target as HTMLElement).closest("button, a, input")) shrink(true); }}>
          <HolderOutlined className="float-grip" />
          <div className="float-title">{bar}</div>
          {buttons?.(move)}
          <Button size="small" type="text" icon={<MinusOutlined />} title="Shrink to the bottom edge" aria-label={`Shrink the ${what}`} onClick={() => shrink(true)} />
          <Button size="small" type="text" icon={<CloseOutlined />} title="Close" aria-label={`Close the ${what}`} onClick={onClose} />
        </header>
        <div className="float-body">{children}</div>
      </div>, layer)}
      {small && dock && createPortal(
        <div className="float-tab" role="group" aria-label={label}>
          <button ref={tabButton} type="button" className="float-tab-open" title="Show it again" onClick={() => shrink(false)}>
            {tab}<UpOutlined />
          </button>
          <Button size="small" type="text" icon={<CloseOutlined />} title="Close" aria-label={`Close the ${what}`} onClick={onClose} />
        </div>, dock)}
    </>
  );
}
