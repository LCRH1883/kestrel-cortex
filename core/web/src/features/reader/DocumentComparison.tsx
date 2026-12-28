import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Input, Modal, Select, Space, Spin } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";

type Reference = { label: string; version: number };
type Choice = Reference & { name: string };
type Source = Choice & { reading: number | null; generation: number | null };
type Position = { block: number; order: number; page: number | null; line: number | null; ocr: boolean };
type Passage = Position & { text: string };
type Change = {
  kind: "added" | "removed" | "changed";
  before: Passage | null;
  after: Passage | null;
  before_context: Position | null;
  after_context: Position | null;
  numbers_changed: boolean;
  repeated: boolean;
};
type Comparison = {
  pair: string; left: Source; right: Source; identical_bytes: boolean; compared: boolean;
  limited: boolean; overlap: number | null; changes: Change[]; change_count: number;
};

const key = ({ label, version }: Reference) => JSON.stringify([label, version]);
const labelFor = (source: Reference) => `${source.label} · v${source.version}`;
const labels = { changed: "Changed", added: "Added", removed: "Removed" };

export function DocumentComparison({ code, left, right, choose, close }: {
  code: string; left: Reference; right?: Reference;
  choose: (right?: Reference) => void; close: () => void;
}) {
  const [search, setSearch] = useState("");
  const [findMatches, setFindMatches] = useState(false);
  const base = `proceedings/${encodeURIComponent(code)}/evidence-comparison`;
  const choices = useQuery({
    queryKey: ["comparison-choices", code, search],
    queryFn: ({ signal }) => api<{ versions: Choice[]; limited: boolean }>(
      `${base}/choices${search ? `?${new URLSearchParams({ q: search })}` : ""}`, { signal, cache: "no-store" },
    ),
    retry: false, gcTime: 0,
  });
  const comparison = useQuery({
    queryKey: ["document-comparison", code, left.label, left.version, right?.label, right?.version],
    queryFn: ({ signal }) => api<Comparison>(`${base}?${new URLSearchParams({
      left: left.label, left_version: String(left.version), right: right?.label ?? "", right_version: String(right?.version),
    })}`, { signal, cache: "no-store" }),
    enabled: !!right, retry: false, gcTime: 0,
  });
  const matches = useQuery({
    queryKey: ["comparison-matches", code, left.label, left.version],
    queryFn: ({ signal }) => api<{
      exact: Choice[]; similar: (Choice & { overlap: number; containment: number | null })[]; exact_limited: boolean;
      sampled_up_to: number; sampled_passages: number;
    }>(`${base}/matches?${new URLSearchParams({ label: left.label, version: String(left.version) })}`,
    { signal, cache: "no-store" }),
    enabled: findMatches, retry: false, gcTime: 0,
  });
  const options = (choices.data?.versions ?? []).filter((option) => key(option) !== key(left));
  const selection = right ? key(right) : undefined;
  return <Modal open title="Compare evidence versions" width={1060} onCancel={close}
    footer={<Button onClick={close}>Close</Button>}>
    <p>Compare stored readings without changing either source. PDF text is compared by line and Word text by passage.</p>
    <Space wrap>
      <RefLink to={readerUrl(code, left.label, left.version)}>{labelFor(left)}</RefLink>
      <Input.Search aria-label="Find evidence by label" placeholder="Filter by evidence label" maxLength={80}
        allowClear onSearch={(value) => setSearch(value.trim())} onClear={() => setSearch("")} />
      <Select aria-label="Other evidence version" placeholder="Select another version" style={{ width: 290, maxWidth: "100%" }}
        value={selection} allowClear loading={choices.isPending}
        options={[
          ...(right && !options.some((option) => key(option) === selection)
            ? [{ value: selection, label: labelFor(right) }] : []),
          ...options.map((option) => ({ value: key(option), label: `${labelFor(option)} · ${option.name}` })),
        ]}
        onChange={(value) => choose(options.find((option) => key(option) === value))} />
      <Button size="small" loading={findMatches && matches.isFetching}
        onClick={() => { if (findMatches) void matches.refetch(); else setFindMatches(true); }}>Find similar versions</Button>
    </Space>
    {choices.data?.limited && <p className="muted">Showing up to 40 versions. Filter by evidence label for older versions.</p>}
    {choices.error && <Alert type="warning" title={choices.error.message}
      action={<Button size="small" onClick={() => void choices.refetch()}>Retry</Button>} />}
    {findMatches && matches.error && <Alert type="warning" title={matches.error.message} />}
    {findMatches && !matches.isFetching && !matches.isError && matches.data && <div>
      <p className="muted">Similar text is sampled from the first {matches.data.sampled_passages} passages
        of up to {matches.data.sampled_up_to} recent versions. No match here does not rule out other copies.</p>
      {!matches.data.exact.length && !matches.data.similar.length && <p>No exact or similar versions found in this review.</p>}
      <Space wrap>
        {matches.data.exact.map((source) => <Button key={key(source)} size="small" onClick={() => choose(source)}>
          Compare exact copy: {labelFor(source)}
        </Button>)}
        {matches.data.similar.map((source) => <Button key={key(source)} size="small" onClick={() => choose(source)}>
          Compare similar: {labelFor(source)} ({Math.round(source.overlap * 100)}% overlap
          {source.containment != null && `, ${Math.round(source.containment * 100)}% of selected word sequences`})
        </Button>)}
      </Space>
      {matches.data.exact_limited && <p className="muted">Showing up to 40 byte-identical versions.</p>}
    </div>}
    {right && comparison.isFetching && <p role="status"><Spin size="small" /> Comparing the selected readings…</p>}
    {comparison.error && <Alert type="error" title={comparison.error.message}
      action={<Button size="small" onClick={() => void comparison.refetch()}>Retry</Button>} />}
    {!comparison.isFetching && !comparison.isError && comparison.data && <ComparisonResult code={code} result={comparison.data} />}
  </Modal>;
}

function sourceLink(code: string, source: Source, position?: Position | null) {
  const page = position?.page;
  const location = page ? ` · p. ${page}${position.line == null ? "" : `, line ${position.line}`}`
    : position ? ` · passage ${position.order}` : "";
  return <RefLink to={readerUrl(code, source.label, source.version, page, {
    reading: source.reading, line: position?.line, passage: position?.line == null ? position?.block : undefined,
  })}>
    {labelFor(source)}{location}
  </RefLink>;
}

function ChangeSide({ code, source, passage, context }: {
  code: string; source: Source; passage: Passage | null; context: Position | null;
}) {
  return <div>
    <div>{!passage && <span className="muted">{context ? "Nearby: " : "Source: "}</span>}
      {sourceLink(code, source, passage ?? context)}
    </div>
    {passage && <blockquote>{passage.text}</blockquote>}
    {(passage ?? context)?.ocr && <small>OCR text — check against the page.</small>}
  </div>;
}

function ComparisonResult({ code, result }: { code: string; result: Comparison }) {
  return <section className="reader-document-comparison" aria-label="Comparison result">
    <Space wrap>
      <span>Before: {sourceLink(code, result.left)}{result.left.generation != null && ` · reading ${result.left.generation}`}</span>
      <span>After: {sourceLink(code, result.right)}{result.right.generation != null && ` · reading ${result.right.generation}`}</span>
    </Space>
    {result.identical_bytes ? <Alert type="info" title="The two selected originals are byte-identical." />
      : !result.compared ? <Alert type="warning" title="Both versions need a published reading with comparable text." />
      : <p>{result.change_count
        ? `${result.changes.length} ${result.changes.length === 1 ? "difference" : "differences"} shown.`
        : "No text differences in the compared passages."}{" "}
        Shared text: {Math.round((result.overlap ?? 0) * 100)}%.</p>}
    {result.limited && <Alert type="warning" title="Comparison is incomplete: some passages or differences exceeded the review limits." />}
    {!!result.changes.length && <ol aria-label="Text differences">
      {result.changes.map((change, index) => <li key={`${result.pair}:${index}`}>
        <p><strong>{result.limited && change.kind !== "changed"
          ? (change.kind === "added" ? "Shown only after" : "Shown only before") : labels[change.kind]}</strong>
          {change.numbers_changed && " · Numeric text differs"}
          {change.repeated && " · Repeated wording"}</p>
        <div className="reader-document-comparison-sides">
          <ChangeSide code={code} source={result.left} passage={change.before} context={change.before_context} />
          <ChangeSide code={code} source={result.right} passage={change.after} context={change.after_context} />
        </div>
      </li>)}
    </ol>}
  </section>;
}
