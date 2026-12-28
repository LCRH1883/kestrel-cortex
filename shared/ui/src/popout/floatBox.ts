/** Where a floating window sits. Pure; tested without a browser. */
export interface Box { x: number; y: number; w: number; h: number }
export const MIN_BOX = { w: 340, h: 300 };
const EDGE = 8;

/** Where a window opens the first time: the bottom right, over the details panel rather than the page. */
export function firstBox(vw: number, vh: number, width = 480): Box {
  const w = width, h = Math.min(620, vh - 90);
  return fitBox({ x: vw - w - 20, y: vh - h - 20, w, h }, vw, vh);
}

/** Keep the whole window on the screen, smaller if the screen is. */
export function fitBox(b: Box, vw: number, vh: number): Box {
  const w = Math.min(Math.max(b.w, MIN_BOX.w), vw - 2 * EDGE), h = Math.min(Math.max(b.h, MIN_BOX.h), vh - 2 * EDGE);
  return {
    w, h,
    x: Math.min(Math.max(b.x, EDGE), Math.max(EDGE, vw - w - EDGE)),
    y: Math.min(Math.max(b.y, EDGE), Math.max(EDGE, vh - h - EDGE)),
  };
}

/** The remembered place, or the first one. ``step`` moves a second and third window clear of the one below it. */
export function startBox(kept: unknown, vw: number, vh: number, width?: number, step = 0): Box {
  const b = kept as Box | null;
  const at = b && [b.x, b.y, b.w, b.h].every(Number.isFinite) ? b : firstBox(vw, vh, width);
  return fitBox({ ...at, x: at.x - 32 * step, y: at.y - 32 * step }, vw, vh);
}
