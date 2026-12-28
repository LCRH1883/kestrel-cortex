// The drawn sound without a screen: which bars to draw, which part of a long recording, and where the linked moments are.

/** How far "Show two minutes around here" looks. */
export const CLOSE_S = 120;

export type View = [from: number, to: number];

/** The server's points (base64, one byte each, 0 to 255). */
export function decodePeaks(text: string): Uint8Array {
  return Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
}

/**
 * `bars` heights from 0 to 1 for a part of the recording. Each bar is the loudest point in its time, so a short loud
 * moment never disappears in a long recording. The root lets quiet speech be seen beside loud sound.
 */
export function barsFor(peaks: ArrayLike<number>, perSecond: number, [from, to]: View, bars: number): number[] {
  const out: number[] = [];
  const width = ((to - from) * perSecond) / bars;
  for (let i = 0; i < bars; i++) {
    const a = Math.floor(from * perSecond + i * width + 1e-6);
    const b = Math.max(a + 1, Math.floor(from * perSecond + (i + 1) * width + 1e-6));
    let loudest = 0;
    for (let k = Math.max(0, a); k < b && k < peaks.length; k++) loudest = Math.max(loudest, peaks[k]);
    out.push(Math.sqrt(loudest / 255));
  }
  return out;
}

/** Two minutes around a time, kept inside the recording. */
export function closeView(t: number, duration: number): View {
  const from = Math.max(0, Math.min(t - CLOSE_S / 2, duration - CLOSE_S));
  return [from, Math.min(duration, from + CLOSE_S)];
}

/** The part to draw: all of it, or the two minutes being played; those move on when the time leaves them. */
export function nextView(close: View | null, t: number, duration: number): View {
  if (!close || duration <= CLOSE_S) return [0, duration];
  return t >= close[0] && t <= close[1] ? close : closeView(t, duration);
}

/** Where a moment is in the part drawn, in percent; null when it is outside. */
export function placeIn([from, to]: View, start: number, end: number): { left: number; width: number } | null {
  if (to <= from || end < from || start > to) return null;
  const a = Math.max(start, from);
  const b = Math.min(end, to);
  return { left: ((a - from) / (to - from)) * 100, width: ((b - a) / (to - from)) * 100 };
}

/** What the line under the strip says while there is no drawing, and whether to offer another try. */
export function stripNote(state: string | undefined, reason: string, video: boolean): { text: string; working?: boolean; retry?: boolean } | null {
  if (state === "working") return { text: "Drawing the sound. You can play it now.", working: true };
  if (state !== "failed") return null;
  if (reason === "no_sound") return { text: `This ${video ? "video" : "recording"} has no sound.` };
  return { text: "The sound could not be drawn. You can still play it.", retry: true };
}
