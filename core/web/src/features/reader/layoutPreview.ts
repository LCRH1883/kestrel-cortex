import type { Word } from "@caseorg/viewers/pdf/types";

type Box = [number, number, number, number];
type NoPreview = "sparse" | "complex" | "geometry" | "unclear";
export type LayoutPreview =
  | { status: "candidate"; text: string; columns: [Box, Box] }
  | { status: NoPreview };

const MIN_GUTTER = 0.045;

function sourceLines(points: string[], words: Word[]): Word[][] | null {
  const lines: Word[][] = [];
  let previous = 0;
  for (const word of words) {
    const [start, end, left, top, right, bottom] = word;
    if (!Number.isInteger(start) || !Number.isInteger(end) || start < previous || start >= end ||
        end > points.length || !(0 <= left && left < right && right <= 1 && 0 <= top && top < bottom && bottom <= 1)) {
      return null;
    }
    const gap = points.slice(previous, start).join("");
    if (/\S/u.test(gap) || /\s/u.test(points.slice(start, end).join(""))) return null;
    if (!lines.length || gap.includes("\n")) lines.push([]);
    lines[lines.length - 1].push(word);
    previous = end;
  }
  return /\S/u.test(points.slice(previous).join("")) ? null : lines;
}

function bounds(line: Word[]): Box {
  return [
    Math.min(...line.map((word) => word[2])),
    Math.min(...line.map((word) => word[3])),
    Math.max(...line.map((word) => word[4])),
    Math.max(...line.map((word) => word[5])),
  ];
}

function lineGutter(line: Word[]) {
  if (line.length < 4 || line.some((word, i) => i > 0 && word[2] < line[i - 1][2])) return null;
  let edge = line[0][4];
  let widest: { at: number; left: number; right: number } | null = null;
  for (let at = 1; at < line.length - 1; at++) {
    const left = Math.max(edge, 0.30);
    const right = Math.min(line[at][2], 0.70);
    const width = right - left;
    if (at >= 2 && width >= MIN_GUTTER && (!widest || width > widest.right - widest.left)) {
      widest = { at, left, right };
    }
    edge = Math.max(edge, line[at][4]);
  }
  return widest;
}

/** Preview one unambiguous band of paired lines. All words keep their original spelling and position. */
export function previewLayout(text: string, words: Word[] | null): LayoutPreview {
  if (text.length > 48_000 || (words?.length ?? 0) > 4000) return { status: "complex" };
  if (text.replace(/\s/gu, "").length < 25 || /\uFFFD|\(cid:\d+\)/u.test(text)) return { status: "sparse" };
  const points = Array.from(text);
  const lines = words && sourceLines(points, words);
  if (!lines?.length) return { status: "geometry" };

  const slice = (start: number, end?: number) => points.slice(start, end).join("");
  const lineText = (line: Word[]) => slice(line[0][0], line[line.length - 1][1]);
  const paired = lines.flatMap((line, i) => {
    const gutter = lineGutter(line);
    if (!gutter) return [];
    const left = line.slice(0, gutter.at);
    const right = line.slice(gutter.at);
    if (![left, right].every((side) => /\p{L}/u.test(lineText(side)))) return [];
    return [{ i, gutter, left, right, box: bounds(line) }];
  });
  if (paired.length < 3) return { status: "unclear" };
  const first = paired[0];
  const last = paired[paired.length - 1];
  const commonLeft = Math.max(...paired.map(({ gutter }) => gutter.left));
  const commonRight = Math.min(...paired.map(({ gutter }) => gutter.right));
  if (last.i - first.i + 1 !== paired.length || commonRight - commonLeft < MIN_GUTTER) {
    return { status: "unclear" };
  }
  for (let i = 1; i < paired.length; i++) {
    const { box, left, right } = paired[i];
    const prev = paired[i - 1].box;
    const lineHeight = Math.max(box[3] - box[1], prev[3] - prev[1]);
    if (box[1] < prev[1] || box[1] - prev[3] > 3 * lineHeight || Math.abs(left[0][2] - first.left[0][2]) > 0.035 ||
        Math.abs(right[0][2] - first.right[0][2]) > 0.035) return { status: "unclear" };
  }

  const left = paired.map((row) => row.left);
  const right = paired.map((row) => row.right);
  const before = slice(0, first.left[0][0]);
  const after = slice(last.right[last.right.length - 1][1]);
  return {
    status: "candidate",
    text: before + left.map(lineText).join("\n") + "\n\n" + right.map(lineText).join("\n") + after,
    columns: [bounds(left.flat()), bounds(right.flat())],
  };
}
