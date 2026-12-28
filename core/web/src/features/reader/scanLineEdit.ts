export const retryLanguages = { "en+ko": "English + Korean", ko: "Korean only", en: "English only" };
export type RetryLanguage = keyof typeof retryLanguages;
export type RetryResult = { text: string; language?: RetryLanguage };
export type LineRetries = Record<number, Partial<Record<RetryLanguage, string>>>;

// Only the open review owns these suggestions. Older servers omit the language
// and always read bilingual text, even if a single language was requested.
export function rememberRetry(previous: LineRetries, index: number, result: RetryResult): LineRetries {
  if (!usableReading(result.text)) return previous;
  const language = result.language ?? "en+ko";
  return { ...previous, [index]: { ...previous[index], [language]: result.text } };
}

// Rechecking an already visible alternative adds no new information.
export function newRetryConflict(previous: LineRetries, index: number, current: string, text: string) {
  return usableReading(text) && current !== text && !Object.values(previous[index] ?? {}).includes(text);
}

export function groupedRetries(results: LineRetries) {
  const groups: Record<number, { source: string; text: string }[]> = {};
  for (const [index, row] of Object.entries(results)) {
    const sources = new Map<string, string[]>();
    for (const language of Object.keys(retryLanguages) as RetryLanguage[]) {
      const text = row[language];
      if (text === undefined) continue;
      if (!sources.has(text)) sources.set(text, []);
      sources.get(text)!.push(retryLanguages[language]);
    }
    groups[Number(index)] = Array.from(sources, ([text, labels]) => ({ text, source: labels.join(" / ") }));
  }
  return groups;
}

// A retry can include text from neighbouring lines. Only an explicit choice replaces the draft.
export function usableReading(text: string) {
  return text.trim().length > 0 && text.length <= 1000 && !/[\p{C}\p{Zl}\p{Zp}]/u.test(text);
}

type ScanToken = { text: string; confidence: number | null };

// Offer a retry only for one uncertain word surrounded by reliable words
// in the other script. Never infer a replacement or change the page language.
export function lineLanguageHint(row: ScanToken[]) {
  const words = row.map(({ text, confidence }) => {
    const token = text.normalize("NFC").replace(/^[\p{Pi}("'“‘]+|[.,!?;:)"'”’]+$/gu, "");
    const script: "ko" | "en" | undefined = /^[가-힣]+$/u.test(token) ? "ko" : /^[a-z]+$/iu.test(token) ? "en" : undefined;
    return { token, confidence, script };
  });
  const letters = words.filter(w => /\p{L}/u.test(w.token));
  if (letters.length < 3 || letters.some(w => !w.script)) return;
  const language = letters[0].script;
  const other = letters.filter(w => w.script !== language);
  if (other.length !== 1 || letters.at(-1)?.script !== language) return;
  const { token, confidence } = other[0];
  if (confidence == null || confidence >= .85 || token.length > 12) return;
  if (language === "ko" && (token.length < 2 ||
    /^(?:USD|CAD|EUR|KRW|GBP|JPY|CNY|AUD|HKD|AM|PM|VAT|GST|PST|HST|ID|PDF|CEO|LLC|INC|LTD)$/i.test(token))) return;
  const at = letters.indexOf(other[0]);
  const reliable = (w: Pick<ScanToken, "confidence">) => w.confidence != null && w.confidence >= .85;
  const before = letters.slice(0, at).filter(reliable);
  const after = letters.slice(at + 1).filter(reliable);
  if (!before.length || !after.length || [...before, ...after].reduce((sum, w) => sum + w.token.length, 0) < 5) return;
  return language;
}

export type ScanEdits = {
  edits: Record<number, string>;
  undo: Record<number, string>;
  accepted: number[];
  verified: Record<number, number>;
};

export function scanDraft(previouslyVerified: Record<number, number> = {}): ScanEdits {
  return { edits: {}, undo: {}, accepted: [], verified: { ...previouslyVerified } };
}

export function verifyPosition(state: ScanEdits, line: number, word?: number): ScanEdits {
  const verified = { ...state.verified };
  if (word === undefined) delete verified[line];
  else verified[line] = word;
  return { ...state, verified };
}

export function editLine(state: ScanEdits, line: number, text: string,
  suggestions: { line: number }[] = [], replaced?: string): ScanEdits {
  const undo = { ...state.undo };
  if (replaced === undefined) delete undo[line];
  else undo[line] = replaced;
  return {
    ...verifyPosition(state, line),
    edits: { ...state.edits, [line]: text },
    undo,
    accepted: state.accepted.filter((id) => suggestions[id]?.line !== line),
  };
}

export type Publication = {
  corrections?: Record<number, string>;
  marks?: number[];
  verified_words?: Record<number, number>;
  transcript?: string;
};

// Both the read-only preview and final publication must send exactly the same choices.
export function readingChoices(draft: ScanEdits, scan: boolean, transcript?: string): Publication {
  if (transcript !== undefined) return { transcript };
  if (!scan) return Object.keys(draft.edits).length ? { corrections: draft.edits } : {};
  const choices: Publication = { corrections: draft.edits, marks: draft.accepted };
  if (Object.keys(draft.verified).length) choices.verified_words = draft.verified;
  return choices;
}

export function reviewTarget(data: Record<string, unknown> | undefined, lineCount: number,
  suggestions: { line: number }[], accepted: number[]) {
  const line = data?.review_line;
  if (typeof line !== "number" || !Number.isInteger(line) || line < 0 || line >= lineCount) return;
  const id = data?.review_suggestion;
  const suggestion = typeof id === "number" && accepted.includes(id) && suggestions[id]?.line === line
    ? id : undefined;
  return { line, suggestion };
}

export function toggleMark(state: ScanEdits, id: number, checked: boolean): ScanEdits {
  const accepted = state.accepted.filter(n => n !== id);
  if (checked) accepted.push(id);
  return { ...state, accepted };
}

// Only act on current selections. An older server may identify just one conflict.
export function conflictingMarks(data: Record<string, unknown> | undefined, lineCount: number,
  suggestions: { line: number }[], accepted: number[]) {
  const first = reviewTarget(data, lineCount, suggestions, accepted)?.suggestion;
  if (first === undefined) return [];
  const ids = data?.review_conflicts;
  if (!Array.isArray(ids) || ids[0] !== first) return [first];
  const selected = new Set(accepted);
  for (const id of ids) {
    const row = suggestions[id]?.line;
    if (!Number.isInteger(id) || !selected.has(id) || !Number.isInteger(row) || row < 0 || row >= lineCount) {
      return [first];
    }
  }
  return [...new Set<number>(ids)];
}

export function clearConflicts(state: ScanEdits, ids: number[]): ScanEdits {
  const remove = new Set(ids);
  return { ...state, accepted: state.accepted.filter(id => !remove.has(id)) };
}
