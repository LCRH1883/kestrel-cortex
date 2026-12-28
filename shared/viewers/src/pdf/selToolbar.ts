/** Where the PDF selection toolbar goes. Pure; tested without a browser. */

/**
 * Left edge, in page pixels, for a toolbar `width` wide that wants to start at `want`, kept inside the visible
 * part of the viewer (`visibleLeft`..`visibleRight`, also in page pixels). A toolbar wider than the viewer starts
 * at its left edge and wraps.
 */
export function clampToolbarLeft(want: number, width: number, visibleLeft: number, visibleRight: number): number {
  return Math.max(visibleLeft, Math.min(want, visibleRight - width));
}
