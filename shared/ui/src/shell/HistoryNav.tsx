import { ArrowLeftOutlined, ArrowRightOutlined } from "@ant-design/icons";
import { Button, Tooltip } from "antd";
import { useEffect, useState } from "react";
import { useLocation, useNavigationType } from "react-router-dom";

/**
 * Back and forward through the places opened in the workbench, like a browser.
 *
 * - Buttons in the top bar (they also work in the desktop app, which has no browser chrome).
 * - Keyboard: ⌘[ / ⌘] and ⌘← / ⌘→ on macOS; Alt+← / Alt+→ elsewhere. Ignored while typing.
 * - Mouse: the side back/forward buttons (buttons 4 and 5).
 *
 * React Router keeps an index in history.state.idx; the furthest index reached is kept in
 * sessionStorage so "forward" is known after a reload. Navigating to a new place clears it.
 */
const MAX_KEY = "caseorg:navMax";
const IS_MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);

function currentIdx(): number {
  const idx = (window.history.state as { idx?: number } | null)?.idx;
  return typeof idx === "number" ? idx : 0;
}

function readMax(): number {
  try {
    return Number(sessionStorage.getItem(MAX_KEY)) || 0;
  } catch {
    return 0;
  }
}

function writeMax(n: number) {
  try {
    sessionStorage.setItem(MAX_KEY, String(n));
  } catch {
    /* storage unavailable: forward is still known within this page load */
  }
}

let memMax = 0;

function useHistoryPosition() {
  const location = useLocation();
  const navType = useNavigationType();
  const [pos, setPos] = useState({ idx: 0, max: 0 });
  useEffect(() => {
    const idx = currentIdx();
    let max = Math.max(memMax, readMax());
    if (navType === "PUSH") max = idx;
    else max = Math.max(max, idx);
    memMax = max;
    writeMax(max);
    setPos({ idx, max });
  }, [location.key, navType]);
  return { canBack: pos.idx > 0, canForward: pos.idx < pos.max };
}

/** Go one step, unless the browser already did (some browsers act on the mouse buttons themselves). */
function step(delta: -1 | 1, guardMs = 0) {
  const start = window.location.href + currentIdx();
  if (!guardMs) {
    window.history.go(delta);
    return;
  }
  window.setTimeout(() => {
    if (window.location.href + currentIdx() === start) window.history.go(delta);
  }, guardMs);
}

function isEditing(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el || !el.closest) return false;
  return !!el.closest("input, textarea, select, [contenteditable=''], [contenteditable='true'], .cm-editor, .ProseMirror");
}

export function HistoryNav() {
  const { canBack, canForward } = useHistoryPosition();

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.defaultPrevented || e.repeat || isEditing(e.target)) return;
      let delta: -1 | 1 | 0 = 0;
      if (IS_MAC && e.metaKey && !e.altKey && !e.ctrlKey && !e.shiftKey) {
        if (e.key === "[" || e.key === "ArrowLeft") delta = -1;
        else if (e.key === "]" || e.key === "ArrowRight") delta = 1;
      } else if (!IS_MAC && e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
        if (e.key === "ArrowLeft") delta = -1;
        else if (e.key === "ArrowRight") delta = 1;
      }
      if (!delta) return;
      e.preventDefault();
      step(delta);
    }
    function onMouseUp(e: MouseEvent) {
      if (e.button !== 3 && e.button !== 4) return;
      e.preventDefault();
      // If the browser navigates on its own despite preventDefault, don't step twice.
      step(e.button === 3 ? -1 : 1, 150);
    }
    function onMouseDown(e: MouseEvent) {
      if (e.button === 3 || e.button === 4) e.preventDefault();
    }
    window.addEventListener("keydown", onKey);
    window.addEventListener("mouseup", onMouseUp, true);
    window.addEventListener("mousedown", onMouseDown, true);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("mouseup", onMouseUp, true);
      window.removeEventListener("mousedown", onMouseDown, true);
    };
  }, []);

  const backKeys = IS_MAC ? "⌘[" : "Alt+←";
  const fwdKeys = IS_MAC ? "⌘]" : "Alt+→";
  return (
    <span className="history-nav" role="group" aria-label="History">
      <Tooltip title={`Back (${backKeys})`}>
        <Button
          size="small"
          type="text"
          icon={<ArrowLeftOutlined />}
          aria-label="Back"
          aria-keyshortcuts={IS_MAC ? "Meta+[" : "Alt+ArrowLeft"}
          disabled={!canBack}
          onClick={() => step(-1)}
        />
      </Tooltip>
      <Tooltip title={`Forward (${fwdKeys})`}>
        <Button
          size="small"
          type="text"
          icon={<ArrowRightOutlined />}
          aria-label="Forward"
          aria-keyshortcuts={IS_MAC ? "Meta+]" : "Alt+ArrowRight"}
          disabled={!canForward}
          onClick={() => step(1)}
        />
      </Tooltip>
    </span>
  );
}
