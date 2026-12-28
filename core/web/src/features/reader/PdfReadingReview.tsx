import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Modal, Select, Space, Spin } from "antd";
import { InvoiceSuggestions } from "@caseorg/ui/InvoiceSuggestions";
import { useMemo, useRef, useState } from "react";
import { api, ApiError, apiUrl } from "@caseorg/api-client/api";
import type { Rect, Word } from "@caseorg/viewers/pdf/types";
import { markedText, ReadingMarkPreview } from "./ReadingMarkPreview";
import {
  clearConflicts, editLine, groupedRetries, lineLanguageHint, newRetryConflict, readingChoices, rememberRetry, retryLanguages,
  scanDraft, toggleMark, usableReading, verifyPosition, type LineRetries, type Publication, type RetryLanguage, type RetryResult,
} from "./scanLineEdit";
import { storedMarkRuns, type StoredMarks, scanMarkPreview, scanSources, selectScanWord } from "./scanMarkPreview";
import { ReadingNumberChanges } from "./ReadingNumberChanges";
import { PdfReviewSource, type ReviewMark } from "./PdfReviewSource";

type Engine = "layout" | "ocr" | "scan";
const actions: Record<Engine, string> = { layout: "Analyze layout", ocr: "Try alternate OCR", scan: "Check scan and markings" };

interface Draft {
  id: number;
  engine: Engine;
  page: number;
  state: "pending" | "running" | "ready" | "failed";
  error: string | null;
}

interface ReadingList {
  parent: number | null;
  engines: Engine[];
  previews: Draft[];
  history: { id: number; generation: number; status: string }[];
}

interface Side {
  alternatives?: Record<number, string>;
  marks?: StoredMarks;
  text: string;
  words: Word[] | null;
  regions?: Region[];
  lines?: Line[];
}

interface Region {
  label: string;
  box: Rect;
  cells: { box: Rect; row: number; column: number; row_span: number; column_span: number; text: string; words?: number[]; needs_review?: boolean }[];
}

interface Line {
  start: number;
  end: number;
  score: number;
  polygon: [number, number][];
  uncertain: boolean;
  original?: string;
  reviewed_from?: string;
}

type Published = { run: number; affected_citations: number };
type Proposed = Side & {
  previously_verified?: Record<number, number>;
  fields?: { name: string; words?: number[]; box: Rect; value: { value: string; currency?: string } }[];
  tokens?: { text: string; confidence: number | null; box: Rect }[][];
  suggestions?: { line: number; word: number; text: string; kind: "struck" | "underlined"; box: Rect }[];
  cursive?: string;
  promotable: boolean;
  unmatched?: number;
};
type Stored = Side & { origin: string; page_level?: boolean };

type Comparison = Draft & {
  parent?: number;
  stored?: Stored;
  proposed?: Proposed;
};

interface Props {
  code: string;
  label: string;
  version: number;
  page: number;
  runId?: number;
  sparse: boolean;
  onPublish: (run: number, affectedCitations: number) => Promise<void>;
  close: () => void;
}

const reviewsEndpoint = (code: string, label: string, version: number) =>
  `proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label)}/versions/${version}/pdf-reviews`;

function useReadings({ code, label, version, runId }: Pick<Props, "code" | "label" | "version" | "runId">, enabled = true) {
  return useQuery({
    queryKey: ["pdf-reviews", code, label, version, runId],
    queryFn: ({ signal }) => api<ReadingList>(reviewsEndpoint(code, label, version), { signal, cache: "no-store" }),
    enabled,
    retry: false,
    gcTime: 0,
  });
}

/** Whether "Review page reading" has anything to offer for this page. */
export function useCanReviewReading(at: Pick<Props, "code" | "label" | "version" | "runId"> & { page: number; enabled: boolean }) {
  const { data, isError } = useReadings(at, at.enabled);
  return at.enabled && (isError || !!data?.engines.length || !!data?.history.length
    || !!data?.previews.some((draft) => draft.page === at.page));
}

/** The window opened by "Review page reading" in the reader's ⋯ menu. */
export function PdfReadingReview({ code, label, version, page, runId, sparse, onPublish, close }: Props) {
  const catalogue = useReadings({ code, label, version, runId });
  return <ReadingDialog key={page} endpoint={reviewsEndpoint(code, label, version)} page={page}
    sparse={sparse} onPublish={onPublish} catalogue={catalogue} close={close} />;
}

function ReadingDialog({ endpoint, page, sparse, onPublish, catalogue, close }: {
  endpoint: string;
  page: number;
  sparse: boolean;
  onPublish: Props["onPublish"];
  catalogue: { data?: ReadingList; error: Error | null; isFetching: boolean; refetch: () => Promise<unknown> };
  close: () => void;
}) {
  const cache = useQueryClient();
  const [draft, setDraft] = useState<number>();
  const [prior, setPrior] = useState<number>();
  const [restoreConfirmed, setRestoreConfirmed] = useState(false);
  const parent = catalogue.data?.parent;
  const detail = useQuery({
    queryKey: ["pdf-review-draft", endpoint, draft],
    queryFn: ({ signal }) => api<Comparison>(`${endpoint}/${draft}`, { signal, cache: "no-store" }),
    enabled: draft != null,
    refetchInterval: (query) => !query.state.error
      && (query.state.data?.state === "running" || query.state.data?.state === "pending") ? 1500 : false,
    retry: false,
    gcTime: 0,
  });
  const ready = !detail.isError && detail.data?.parent === parent && detail.data?.page === page
    && detail.data?.state === "ready" ? detail.data : undefined;
  const action = useMutation({
    mutationFn: async (operation: { engine: Engine; retry?: number } | "discard" | Publication | "restore") => {
      if (typeof operation === "object" && "engine" in operation) {
        const result = await post<Draft>(endpoint, { ...operation, parent, page });
        setDraft(result.id);
        await catalogue.refetch();
      } else if (operation === "discard") {
        await api(`${endpoint}/${draft}`, { method: "DELETE" });
        setDraft(undefined);
        cache.removeQueries({ queryKey: ["pdf-review-draft", endpoint, draft] });
        await catalogue.refetch();
      } else {
        const result = operation === "restore"
          ? await post<Published>(`${endpoint}/restore`, { confirmed: restoreConfirmed, parent, prior })
          : await post<Published>(`${endpoint}/${draft}`, { confirmed: true, ...operation });
        await onPublish(result.run, result.affected_citations);
        close();
      }
    },
  });
  function choose(engine: Engine) {
    action.reset();
    setPrior(undefined);
    setRestoreConfirmed(false);
    const existing = catalogue.data?.previews.find((item) => item.engine === engine && item.page === page);
    if (existing) setDraft(existing.id);
    else {
      setDraft(undefined);
      action.mutate({ engine });
    }
  }
  const lineFailure = ready?.proposed && action.error instanceof ApiError && action.error.status === 422
    && typeof action.error.data?.review_line === "number" && typeof action.variables === "object"
    && !("engine" in action.variables) ? { choices: action.variables, error: action.error } : undefined;
  const errors = (lineFailure ? null : action.error) ?? catalogue.error ?? (draft != null ? detail.error : null);
  const engines = new Set(catalogue.data?.engines);
  for (const item of catalogue.data?.previews ?? []) if (item.page === page) engines.add(item.engine);
  const failed = !detail.isError && detail.data?.state === "failed" ? detail.data : undefined;
  return (
    <Modal open title={`Review reading · page ${page}`} width={1240} onCancel={close}
      closable={!action.isPending} mask={{ closable: false }} keyboard={!action.isPending}
      footer={<Button onClick={close} disabled={action.isPending}>Close</Button>}>
      <p className="muted">Preview one page locally. Nothing changes until you publish or restore a reading.</p>
      {errors && <Alert type="error" title={errors.message}
        action={<Button size="small" onClick={() => { void catalogue.refetch(); if (draft != null) void detail.refetch(); }}>Refresh</Button>} />}
      <Space wrap>
        {Array.from(engines, (engine) => (
          <Button key={engine} disabled={action.isPending || catalogue.isFetching}
            onClick={() => choose(engine)}>{actions[engine]}</Button>
        ))}
        {draft != null && <Button disabled={action.isPending} onClick={() => action.mutate("discard")}>Discard preview</Button>}
      </Space>
      {sparse && catalogue.data?.engines.includes("ocr") && (
        <p className="muted">The stored text may be sparse or garbled. Check the PDF and consider alternate OCR.</p>
      )}
      {((draft != null && detail.isPending) || action.isPending) && <Spin aria-label="Working on PDF review" />}
      {!detail.isError && draft != null && detail.data && <>
        {detail.data.state === "pending" && <p role="status">Waiting for the local worker.</p>}
        {detail.data.state === "running" && <p role="status">Analyzing this page locally.</p>}
      </>}
      {failed && <Alert type="warning" title={failed.error ?? "The PDF review failed."}
        action={catalogue.data?.engines.includes(failed.engine) && (
          <Button size="small" disabled={action.isPending || catalogue.isFetching}
            onClick={() => action.mutate({ engine: failed.engine, retry: failed.id })}>Retry preview</Button>
        )} />}
      {ready?.stored && ready.proposed && (
        <ReadingComparison failure={lineFailure} key={ready.id} endpoint={`${endpoint}/${ready.id}`} url={apiUrl(`${endpoint}/${ready.id}/source`)}
          page={page} engine={ready.engine} stored={ready.stored} proposed={ready.proposed} showPublish={prior == null}
          disabled={action.isPending || catalogue.isFetching} publish={(payload) => action.mutate(payload)} />
      )}
      {!!catalogue.data?.history.length && (
        <Space wrap className="reader-review-controls">
          <Select aria-label="Earlier reading" placeholder="Choose an earlier reading" value={prior}
            allowClear disabled={action.isPending}
            onChange={(id) => { setPrior(id); setRestoreConfirmed(false); action.reset(); }}
            options={catalogue.data.history.map(({ id, generation, status }) => ({
              value: id, label: `Reading ${generation}${status === "needs_review" ? " (incomplete)" : ""}`,
            }))} />
          {prior != null && <>
            <Checkbox checked={restoreConfirmed} onChange={(event) => setRestoreConfirmed(event.target.checked)}>
              Make this earlier reading current as a new generation.
            </Checkbox>
            <Button disabled={!restoreConfirmed || action.isPending || catalogue.isFetching}
              onClick={() => action.mutate("restore")}>Restore reading</Button>
          </>}
        </Space>
      )}
    </Modal>
  );
}

function post<T>(url: string, body: Record<string, unknown>) {
  return api<T>(url, { method: "POST", body: JSON.stringify(body) });
}

function ReadingComparison({ failure, endpoint, url, page, engine, stored, proposed, showPublish, disabled, publish }: {
  endpoint: string;
  url: string;
  page: number;
  engine: Engine;
  stored: Stored;
  proposed: Proposed;
  showPublish: boolean;
  disabled: boolean;
  failure?: { choices: Publication; error: Error };
  publish: (payload: Publication) => void;
}) {
  const [draft, setDraft] = useState(() => scanDraft(proposed.previously_verified));
  const { edits, accepted, undo, verified } = draft;
  function chooseMark(id: number, checked: boolean) {
    setConfirmed(false);
    setDraft((old) => toggleMark(old, id, checked));
  }
  function verifyWord(line: number, word?: number) {
    setConfirmed(false);
    setDraft((old) => verifyPosition(old, line, word));
  }
  const lineInputs = useRef(new Map<number, HTMLInputElement>());
  const [language, setLanguage] = useState<RetryLanguage>("en+ko");
  const [results, setResults] = useState<LineRetries>({});
  const readings = useMemo(() => groupedRetries(results), [results]);
  function changeLine(index: number, text: string, replaced?: string) {
    setConfirmed(false);
    setDraft((old) => editLine(old, index, text, proposed.suggestions, replaced));
  }
  const hints = useMemo(() => proposed.tokens?.map(lineLanguageHint), [proposed.tokens]);
  const retry = useMutation({
    mutationFn: async ({ index, language }: { index: number; language: RetryLanguage }) => {
      const result = await post<RetryResult>(endpoint, { reread: index, language });
      if (!usableReading(result.text)) {
        throw new Error(result.text.trim() ? "The retry did not return a usable single line." : "No text found.");
      }
      return result;
    },
    onSuccess: (result, { index }) => {
      const line = proposed.lines?.[index];
      if (!line) return;
      const current = edits[index] ?? Array.from(proposed.text).slice(line.start, line.end).join("");
      if (newRetryConflict(results, index, current, result.text)) setConfirmed(false);
      setResults((old) => rememberRetry(old, index, result));
    },
    gcTime: 0,
  });
  function suggestedRetry(index: number) {
    const hint = hints?.[index];
    if (!hint || hint === language || edits[index] !== undefined || results[index]?.[hint] !== undefined) return null;
    return <Button size="small" disabled={disabled || retry.isPending}
      title="An uncertain word uses a different alphabet from the surrounding words."
      onClick={() => retry.mutate({ index, language: hint })}>
      Try {retryLanguages[hint]}
    </Button>;
  }
  const [mark, setMark] = useState<ReviewMark>();
  const [sourceReady, setSourceReady] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [usePage, setUsePage] = useState(false);
  const [transcript, setTranscript] = useState(proposed.cursive ?? "");
  const choices = useMemo(() => readingChoices(draft, engine === "scan", usePage ? transcript : undefined),
    [draft, engine, usePage, transcript]);
  const hasMarks = !!(stored.marks?.struck?.length || stored.marks?.underlined?.length || accepted.length);
  const sources = useMemo(() => proposed.tokens && proposed.lines
    ? scanSources(proposed.tokens, proposed.lines, proposed.text, edits) : undefined, [proposed, edits]);
  function jumpToLine(index: number, id?: number) {
    const line = proposed.lines?.[index];
    if (!line) return;
    const hint = id === undefined ? undefined : proposed.suggestions?.[id];
    setMark(hint ? { id: "mark-" + id, box: hint.box, label: hint.text }
      : { id: "proposed:line:" + line.start, polygon: line.polygon, label: "OCR line " + (index + 1) });
    const input = lineInputs.current.get(index);
    input?.focus({ preventScroll: true });
    input?.scrollIntoView({ block: "center" });
  }
  function locate(next: ReviewMark) {
    setMark((current) => current?.id === next.id ? undefined : next);
  }
  return <>
    {proposed.cursive !== undefined && <Checkbox checked={usePage} disabled={disabled}
      onChange={(event) => {
        setUsePage(event.target.checked);
        setConfirmed(false);
        setMark(undefined);
      }}>Transcribe the entire handwritten page</Checkbox>}
    {engine === "scan" && !usePage && <Space>
      <span>Line reread language</span>
      <Select<RetryLanguage> aria-label="Line reread language" value={language}
        disabled={disabled || retry.isPending} onChange={setLanguage}
        options={Object.entries(retryLanguages).map(([value, label]) => ({ value, label }))} />
    </Space>}
    <div className="reader-layout-text reader-review-comparison">
      <PdfReviewSource url={url} page={page} mark={mark} onReady={(ready) => {
        setSourceReady(ready);
        if (!ready) setConfirmed(false);
      }} />
      <SideBySide title={`Stored text${stored.page_level ? " (page transcript)" : stored.origin === "ocr" ? " (OCR)" : ""}`} side={stored}
        sideName="stored" active={mark?.id} locate={locate} />
      {usePage ? <section className="reader-review-side">
        <Alert type="warning" title={proposed.cursive
          ? "AI drafts can invent or omit words. Check every line. Citations will cover the whole page."
          : "No draft available. Enter the full text. Citations will cover the whole page."} />
        <textarea aria-label="Page transcript" style={{ width: "100%" }} rows={16} maxLength={12000}
          disabled={disabled || !showPublish} value={transcript} onChange={(event) => {
            setConfirmed(false);
            setTranscript(event.target.value);
          }} />
      </section> : <SideBySide title={engine !== "layout" ? "Proposed OCR text" : "Proposed layout order"} side={proposed}
        sideName="proposed" edits={edits} sources={sources} lineInputs={lineInputs}
        retry={engine === "scan" ? (index, current) => <>
          {sources?.lineOnly.has(index) && <WordPosition
            replacement={sources.replacements.get(index)} verified={verified[index]}
            previous={edits[index] === undefined && proposed.previously_verified?.[index] !== undefined}
            disabled={disabled || !showPublish} verify={(word) => verifyWord(index, word)}
            locate={(word, label) => locate({ id: `position-${index}`, box: proposed.tokens![index][word].box, label })} />}
          {proposed.tokens?.[index].map((word, i) => {
            if (word.confidence != null && word.confidence >= (/\p{N}/u.test(word.text) ? .95 : .85)) return null;
            const range = sources?.selection(index, i);
            const id = `token-${index}-${i}`;
            const score = word.confidence == null ? "unknown" : Math.round(word.confidence * 100) + "%";
            return <Button key={i} size="small" type="link" aria-pressed={mark?.id === id} onClick={() => {
              locate({ id, box: word.box, label: word.text });
              if (mark?.id !== id) selectScanWord(lineInputs.current.get(index), current, range);
            }}>{range ? `Check “${word.text}” · ${score}` : `Locate original “${word.text}”`}</Button>;
          })}
          <Button size="small" disabled={disabled || retry.isPending}
            onClick={() => retry.mutate({ index, language })}>Read line again</Button>
          {suggestedRetry(index)}
          {retry.variables?.index === index && retry.isError && <span role="alert">
            {retry.error.message}{readings[index]?.length ? " Earlier suggestions are still shown." : ""}
          </span>}
          {readings[index]?.map(({ source, text }) => <div key={source}>
            <strong>{source}</strong> · {text || "No text found"}
            {text === current && text && <span> · Matches draft</span>}
            {showPublish && text !== current && usableReading(text) &&
              <Button size="small" disabled={disabled || retry.isPending}
                aria-label={`Use this reading from ${source} on line ${index + 1}`}
                onClick={() => changeLine(index, text, current)}>Use this reading</Button>}
          </div>)}
          {showPublish && undo[index] !== undefined &&
            <Button size="small" disabled={disabled}
              onClick={() => changeLine(index, undo[index])}>Undo replacement</Button>}
        </> : undefined} onEdit={engine !== "layout" && showPublish && !disabled ? changeLine : undefined} active={mark?.id} locate={locate} />}
    </div>
    {!usePage && proposed.lines ? <ReadingNumberChanges stored={stored} proposed={proposed}
      edits={edits} rereads={readings} jump={jumpToLine} locate={locate} disabled={disabled} /> : null}
    {!!proposed.suggestions?.length && <fieldset disabled={disabled || !showPublish}>
      <legend>Confirm markings on the scan</legend>
      <p>Check each new mark you want to apply. Existing marks stay in place. Correct the line above first if the wording is wrong.</p>
      <ScanMarkChoices proposed={proposed} edits={edits} accepted={accepted} locate={locate}
        toggle={chooseMark} />
    </fieldset>}
    {proposed.fields && <InvoiceSuggestions fields={proposed.fields}
      needsReview={sources?.changed ? (field) => sources.needsReview(field.words) : undefined}
      locate={(field, index) => locate({ id: "field-" + index, box: field.box, label: field.name })} />}
    {!!proposed.unmatched && <Alert type="warning"
      title={`${proposed.unmatched} words did not match a region or an unambiguous cell. This layout cannot be published.`} />}
    {hasMarks && (usePage || proposed.promotable) && showPublish &&
      <ReadingMarkPreview endpoint={endpoint} choices={choices} disabled={disabled || !sourceReady}
        rejected={failure?.choices === choices ? failure.error : undefined}
        lineCount={proposed.lines?.length ?? 0} suggestions={proposed.suggestions ?? []}
        clear={(ids) => {
          setConfirmed(false);
          setDraft((old) => clearConflicts(old, ids));
        }}
        jump={jumpToLine} />}
    {(usePage || proposed.promotable) && showPublish && (
      <Space wrap className="reader-review-controls">
        {retry.isPending && <span role="status">Reading line {retry.variables.index + 1}…</span>}
        <Checkbox checked={confirmed} disabled={!sourceReady || disabled || retry.isPending} onChange={(event) => setConfirmed(event.target.checked)}>
          {usePage ? "I verified the entire transcript against the PDF and accept page-level citations."
            : "I checked the text, positions and amounts against the PDF."}
        </Checkbox>
        <Button type="primary" disabled={!sourceReady || !confirmed || disabled || retry.isPending || (usePage ? !transcript.trim() : Object.values(edits).some((s) => !s.trim()))}
          onClick={() => publish(choices)}>Publish reading</Button>
      </Space>
    )}
  </>;
}

function WordPosition({ replacement, verified, previous, disabled, verify, locate }: {
  previous: boolean;
  replacement?: { index: number; original: string; corrected: string };
  verified?: number;
  disabled: boolean;
  verify: (word?: number) => void;
  locate: (word: number, label: string) => void;
}) {
  if (!replacement) return <div>Citations will highlight the whole line.</div>;
  const { index, original, corrected } = replacement;
  return <div>
    <Button type="link" size="small" onClick={() => locate(index, original)}>Locate “{original}”</Button>
    <Checkbox disabled={disabled} checked={verified === index}
      onChange={(event) => verify(event.target.checked ? index : undefined)}>
      {previous ? `Keep the previously verified position for “${corrected}”` : `I verified “${corrected}” at this position`}
    </Checkbox>
    <div className="muted">{verified === index
      ? "Citations will highlight individual words." : "Citations will highlight the whole line."}</div>
  </div>;
}

function ScanMarkChoices({ proposed, edits, accepted, locate, toggle }: {
  proposed: Proposed;
  edits: Record<number, string>;
  accepted: number[];
  locate: (mark: ReviewMark) => void;
  toggle: (index: number, checked: boolean) => void;
}) {
  const points = Array.from(proposed.text);
  const groups = new Map<number, number[]>();
  proposed.suggestions?.forEach(({ line }, i) => {
    if (!groups.has(line)) groups.set(line, []);
    groups.get(line)!.push(i);
  });
  return <>{Array.from(groups, ([index, choices]) => {
    const line = proposed.lines![index];
    const text = edits[index] ?? points.slice(line.start, line.end).join("");
    const preview = scanMarkPreview(proposed.tokens![index], text);
    const marked = new Map<number, string>();
    for (const i of choices) {
      const hint = proposed.suggestions![i];
      const word = preview.positions.get(hint.word);
      if (word !== undefined && accepted.includes(i)) marked.set(word, hint.kind);
    }
    let wordIndex = 0;
    return <div key={index}>
      <p style={{ whiteSpace: "pre-wrap" }}><strong>Line {index + 1} · </strong>
        {preview.parts.map((part, offset) => {
          if (!/\S/u.test(part)) return part;
          const kind = marked.get(wordIndex++);
          if (kind === "struck") return <s key={offset}>{part}</s>;
          if (kind === "underlined") return <u key={offset}>{part}</u>;
          return part;
        })}
      </p>
      {choices.map((i) => {
        const hint = proposed.suggestions![i];
        const word = preview.positions.get(hint.word);
        return <div key={i}>
          <Checkbox disabled={word === undefined} checked={accepted.includes(i)}
            onChange={(event) => toggle(i, event.target.checked)}>
            {hint.kind === "struck" ? "Strike out" : "Underline"} “{word === undefined ? hint.text : preview.words[word]}”
          </Checkbox>
          <Button type="link" size="small" onClick={() => locate({ id: "mark-" + i, box: hint.box, label: hint.text })}>Locate</Button>
          {word === undefined && <span>Check the scan. This word changed or its position is unclear.</span>}
        </div>;
      })}
    </div>;
  })}</>;
}

function SideBySide({ title, side, sideName, active, locate, edits, onEdit, retry, sources, lineInputs }: {
  lineInputs?: React.RefObject<Map<number, HTMLInputElement>>;
  sources?: ReturnType<typeof scanSources>;
  retry?: (index: number, current: string) => React.ReactNode;
  edits?: Record<number, string>;
  onEdit?: (index: number, text: string) => void;
  title: string;
  side: Side;
  sideName: "stored" | "proposed";
  active?: string;
  locate: (mark: ReviewMark) => void;
}) {
  const runs = useMemo(() => side.marks && storedMarkRuns(side.text, side.marks), [side.text, side.marks]);
  function storedText(start?: number, end?: number) {
    return runs && markedText(runs, start, end);
  }
  const words = side.words ?? [];
  const points = side.lines ? Array.from(side.text) : [];
  const tables = side.regions?.filter((region) => region.cells.length);
  const rect = ([x0, y0, x1, y1]: Rect, key: string | number, className?: string) =>
    <rect key={key} className={className} x={x0 * 100} y={y0 * 100} width={(x1 - x0) * 100} height={(y1 - y0) * 100} />;
  const locateButton = (mark: ReviewMark) => (
    <Button size="small" type="link" aria-label={`Locate ${mark.label}`} aria-pressed={active === mark.id}
      onClick={() => locate(mark)}>Locate</Button>
  );
  return <section className="reader-review-side">
    <h3>{title}</h3>
    <figure className="reader-layout-map">
      <svg viewBox="0 0 100 100" role="img" aria-label={`${title}: normalized page positions`}>
        {side.lines
          ? side.lines.map(({ polygon, start, uncertain }) => (
            <polygon key={start} className={uncertain ? "uncertain" : undefined}
              points={polygon.map(([x, y]) => `${x * 100},${y * 100}`).join(" ")} />
          ))
          : words.map(([, , left, top, right, bottom], index) => rect([left, top, right, bottom], index))}
        {side.regions?.flatMap((region, i) => [
          rect(region.box, `r${i}`, "region"),
          ...region.cells.map((cell, j) => rect(cell.box, `c${i}:${j}`, "cell")),
        ])}
      </svg>
      <figcaption>{side.lines ? "Detected line polygons. Dashed outlines mark uncertain lines."
        : tables?.length ? "Word boxes, layout regions and detected table cells." : "Text positions relative to the page."}</figcaption>
    </figure>
    {side.lines ? (
      <ol aria-label="Recognized lines and confidence">
        {side.lines.map((line, index) => {
          const text = points.slice(line.start, line.end).join("");
          return <li key={line.start}>
            {onEdit ? <input aria-label={`Correct OCR line ${index + 1}`} maxLength={1000}
              ref={(input) => {
                if (input) lineInputs?.current.set(index, input);
                else lineInputs?.current.delete(index);
              }}
              style={{ width: "100%" }} value={edits?.[index] ?? text}
              onChange={(event) => onEdit(index, event.target.value)} /> : edits?.[index] ?? storedText(line.start, line.end) ?? text}{" "}
            {retry?.(index, edits?.[index] ?? text)}
            {side.alternatives?.[index] && <div>Handwriting alternative · {side.alternatives[index]}</div>}
            {line.original && <div>First reading · {line.original}</div>}
            {line.reviewed_from && <div>Before review · {line.reviewed_from}</div>}
            {edits?.[index] != null && edits[index] !== text && <div>Before edit · {text}</div>}
            <span className="muted">(Initial OCR {Math.round(line.score * 100)}%{line.uncertain ? ", uncertain text" : ""})</span>
            {/\p{N}/u.test(edits?.[index] ?? text) && <strong className="reader-review-numbers">Check numbers</strong>}
            {locateButton({ id: `${sideName}:line:${line.start}`, label: `${sideName} OCR line ${index + 1}`, polygon: line.polygon })}
          </li>;
        })}
      </ol>
    ) : <pre>{side.text ? storedText() ?? side.text : "No readable text."}</pre>}
    {tables?.map((region, index) => (
      <details key={index}>
        <summary>Table {index + 1}: {region.cells.length} detected cells</summary>
        <table>
          <thead><tr><th>Row</th><th>Column</th><th>Span (rows × columns)</th><th>Text</th></tr></thead>
          <tbody>{region.cells.map((cell, i) => <tr key={i}>
            <td>{cell.row + 1}</td><td>{cell.column + 1}</td><td>{cell.row_span} × {cell.column_span}</td>
            <td>{cell.needs_review || sources?.needsReview(cell.words)
              ? <strong>Check corrected line against scan</strong> : cell.text}{" "}{locateButton({
              id: `${sideName}:table:${index}:${i}`,
              label: `${sideName} table ${index + 1}, row ${cell.row + 1}, column ${cell.column + 1}`,
              box: cell.box,
            })}</td>
          </tr>)}</tbody>
        </table>
      </details>
    ))}
  </section>;
}
