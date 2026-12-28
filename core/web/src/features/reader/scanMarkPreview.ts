// Keep this in step with pdf_scan._reviewed_positions. The server checks every selection again.
function key(text: string) {
  return /^[0-9]+[.-]$/.test(text) ? text.slice(0, -1) : text;
}

export function scanMarkPreview(original: { text: string }[], text: string) {
  const parts = text.split(/(\s+)/u);
  const words = parts.filter((part) => /\S/u.test(part));
  const before = original.map((word) => key(word.text));
  const after = words.map(key);
  const positions = new Map<number, number>();
  const unchanged = before.length === after.length && before.every((word, i) => word === after[i]);
  for (const reverse of [false, true]) {
    for (let i = 0; i < Math.min(before.length, after.length); i++) {
      const from = reverse ? before.length - 1 - i : i;
      const to = reverse ? after.length - 1 - i : i;
      const token = before[from];
      if (token !== after[to]) break;
      if (unchanged || (before.indexOf(token) === before.lastIndexOf(token)
          && after.indexOf(token) === after.lastIndexOf(token))) positions.set(from, to);
    }
  }
  return { parts, words, positions };
}

// Cell and invoice word IDs refer to the original scan, even after a line is edited.
// Match pdf_scan.reviewed_regions. Punctuation changes matter for monetary values.
export function scanSources(tokens: { text: string }[][], lines: { start: number; end: number }[],
  text: string, edits: Record<number, string>) {
  const points = Array.from(text);
  const stable = new Set<number>();
  const lineOnly = new Set<number>();
  const replacements = new Map<number, { index: number; original: string; corrected: string }>();
  const selections: Map<number, { start: number; end: number }>[] = [];
  let offset = 0;
  tokens.forEach((row, index) => {
    const line = lines[index];
    if (line) {
      const current = edits[index] ?? points.slice(line.start, line.end).join("");
      const { words, positions } = scanMarkPreview(row, current);
      if (words.length !== row.length || positions.size !== row.length) {
        lineOnly.add(index);
        if (words.length === row.length) {
          const changes = words.flatMap((word, i) => word === row[i].text ? [] : [i]);
          if (changes.length === 1) {
            const i = changes[0];
            const original = row[i].text;
            if (row.filter(t => t.text === original).length === 1 && words.indexOf(words[i]) === words.lastIndexOf(words[i])) {
              replacements.set(index, { index: i, original, corrected: words[i] });
            }
          }
        }
      }
      // Browser selections use UTF-16 offsets within the input, while page offsets count code points.
      const matches = Array.from(current.matchAll(/\S+/gu));
      const ranges = new Map<number, { start: number; end: number }>();
      positions.forEach((to, from) => {
        if (words[to] !== row[from].text) return;
        const start = matches[to].index;
        ranges.set(from, { start, end: start + words[to].length });
        if (words.length === row.length) stable.add(offset + from);
      });
      selections[index] = ranges;
    }
    offset += row.length;
  });
  return {
    lineOnly, replacements,
    selection: (line: number, word: number) => selections[line]?.get(word),
    changed: stable.size !== offset,
    needsReview: (ids?: number[]) => !ids?.length || ids.some((id) => !stable.has(id)),
  };
}

export function selectScanWord(input: Pick<HTMLInputElement, "value" | "focus" | "setSelectionRange"> | undefined,
  current: string, range?: { start: number; end: number }) {
  if (!input || !range || input.value !== current) return;
  input.focus();
  if (input.value === current) input.setSelectionRange(range.start, range.end);
}

export type StoredMarks = Partial<Record<"struck" | "underlined", [number, number][]>>;

// A stored range may cross OCR lines. Slice by code point, including for supplementary characters.
export function storedMarkRuns(text: string, marks: StoredMarks) {
  const points = Array.from(text);
  const styles = new Uint8Array(points.length);
  for (const kind of ["struck", "underlined"] as const) {
    for (const [start, end] of marks[kind] ?? []) {
      if (start < 0 || end > points.length || end <= start) continue;
      for (let i = start; i < end; i++) styles[i] |= kind === "struck" ? 1 : 2;
    }
  }
  return (start = 0, end = points.length) => {
    const runs = [];
    while (start < end) {
      const style = styles[start];
      let next = start + 1;
      while (next < end && styles[next] === style) next++;
      runs.push({ text: points.slice(start, next).join(""), struck: !!(style & 1), underlined: !!(style & 2) });
      start = next;
    }
    return runs;
  };
}
