import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Modal, Select, Space, Spin } from "antd";
import { useState } from "react";
import { api, apiUrl } from "@caseorg/api-client/api";
import type { Rect, Word } from "@caseorg/viewers/pdf/types";
import { PdfReviewSource, type ReviewMark } from "./PdfReviewSource";

type Engine = "layout" | "ocr";
const actions: Record<Engine, string> = { layout: "Analyze layout", ocr: "Try alternate OCR" };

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
  text: string;
  words: Word[] | null;
  regions?: Region[];
  lines?: Line[];
}

interface Region {
  label: string;
  box: Rect;
  cells: { box: Rect; row: number; column: number; row_span: number; column_span: number; text: string }[];
}

interface Line {
  start: number;
  end: number;
  score: number;
  polygon: [number, number][];
  uncertain: boolean;
}

type Proposed = Side & { promotable: boolean; unmatched?: number };
type Stored = Side & { origin: string };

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
  onPublish: (run: number) => Promise<void>;
}

export function PdfReadingReview({ code, label, version, page, runId, sparse, onPublish }: Props) {
  const [open, setOpen] = useState(false);
  const endpoint = `proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label)}/versions/${version}/pdf-reviews`;
  const catalogue = useQuery({
    queryKey: ["pdf-reviews", code, label, version, runId],
    queryFn: ({ signal }) => api<ReadingList>(endpoint, { signal, cache: "no-store" }),
    retry: false,
    gcTime: 0,
  });
  if (!catalogue.data?.engines.length && !catalogue.data?.history.length
    && !catalogue.data?.previews.some((draft) => draft.page === page) && !catalogue.isError) return null;
  return <>
    <Button size="small" onClick={() => setOpen(true)}>Review page reading</Button>
    {open && <ReadingDialog key={page} endpoint={endpoint} page={page}
      sparse={sparse} onPublish={onPublish} catalogue={catalogue} close={() => setOpen(false)} />}
  </>;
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
    mutationFn: async (operation: { engine: Engine; retry?: number } | "discard" | "publish" | "restore") => {
      if (typeof operation === "object") {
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
          ? await post<{ run: number }>(`${endpoint}/restore`, { confirmed: restoreConfirmed, parent, prior })
          : await post<{ run: number }>(`${endpoint}/${draft}`, { confirmed: true });
        await onPublish(result.run);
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
  const errors = action.error ?? catalogue.error ?? (draft != null ? detail.error : null);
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
        <ReadingComparison key={ready.id} url={apiUrl(`${endpoint}/${ready.id}/source`)}
          page={page} engine={ready.engine} stored={ready.stored} proposed={ready.proposed} showPublish={prior == null}
          disabled={action.isPending || catalogue.isFetching} publish={() => action.mutate("publish")} />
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

function ReadingComparison({ url, page, engine, stored, proposed, showPublish, disabled, publish }: {
  url: string;
  page: number;
  engine: Engine;
  stored: Stored;
  proposed: Proposed;
  showPublish: boolean;
  disabled: boolean;
  publish: () => void;
}) {
  const [mark, setMark] = useState<ReviewMark>();
  const [sourceReady, setSourceReady] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  function locate(next: ReviewMark) {
    setMark((current) => current?.id === next.id ? undefined : next);
  }
  return <>
    <div className="reader-layout-text reader-review-comparison">
      <PdfReviewSource url={url} page={page} mark={mark} onReady={(ready) => {
        setSourceReady(ready);
        if (!ready) setConfirmed(false);
      }} />
      <SideBySide title={`Stored text${stored.origin === "ocr" ? " (OCR)" : ""}`} side={stored}
        sideName="stored" active={mark?.id} locate={locate} />
      <SideBySide title={engine === "ocr" ? "Proposed OCR text" : "Proposed layout order"} side={proposed}
        sideName="proposed" active={mark?.id} locate={locate} />
    </div>
    {!!proposed.unmatched && <Alert type="warning"
      title={`${proposed.unmatched} words did not match a region or an unambiguous cell. This layout cannot be published.`} />}
    {proposed.promotable && showPublish && (
      <Space wrap className="reader-review-controls">
        <Checkbox checked={confirmed} disabled={!sourceReady || disabled} onChange={(event) => setConfirmed(event.target.checked)}>
          I checked the text, positions and amounts against the PDF.
        </Checkbox>
        <Button type="primary" disabled={!sourceReady || !confirmed || disabled} onClick={publish}>Publish reading</Button>
      </Space>
    )}
  </>;
}

function SideBySide({ title, side, sideName, active, locate }: {
  title: string;
  side: Side;
  sideName: "stored" | "proposed";
  active?: string;
  locate: (mark: ReviewMark) => void;
}) {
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
            {text}{" "}
            <span className="muted">({Math.round(line.score * 100)}%{line.uncertain ? ", uncertain text" : ""})</span>
            {/\p{N}/u.test(text) && <strong className="reader-review-numbers">Check numbers</strong>}
            {locateButton({ id: `${sideName}:line:${line.start}`, label: `${sideName} OCR line ${index + 1}`, polygon: line.polygon })}
          </li>;
        })}
      </ol>
    ) : <pre>{side.text || "No readable text."}</pre>}
    {tables?.map((region, index) => (
      <details key={index}>
        <summary>Table {index + 1}: {region.cells.length} detected cells</summary>
        <table>
          <thead><tr><th>Row</th><th>Column</th><th>Span (rows × columns)</th><th>Text</th></tr></thead>
          <tbody>{region.cells.map((cell, i) => <tr key={i}>
            <td>{cell.row + 1}</td><td>{cell.column + 1}</td><td>{cell.row_span} × {cell.column_span}</td>
            <td>{cell.text}{locateButton({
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
