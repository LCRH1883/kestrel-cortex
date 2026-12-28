import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Input, InputNumber, Select, Space } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import type { PageText } from "@caseorg/viewers/pdf/types";
import { readerModel } from "@caseorg/viewers/source/types";
import { mapTextareaOffset } from "./ocrCitationReviewLogic";
import type { ReviewSegment } from "./ocrCitationTypes";

interface Props {
  code: string;
  label: string;
  version: number;
  runId: number;
  disabled: boolean;
  save: (segment: ReviewSegment) => void;
  cancel: () => void;
  reload: () => void;
}

/** Pick the passage by hand on a page of the current reading. */
export function PageReplacement({ initialPage, pageCount, ...props }: Props & { initialPage: number; pageCount: number | null }) {
  const { code, label, version, runId, disabled, cancel } = props;
  const endpoint = `proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label)}/versions/${version}`;
  const [page, setPage] = useState<number | null>(initialPage);
  const validPage = page != null && Number.isSafeInteger(page) && page >= 1 && (pageCount == null || page <= pageCount);
  const current = useQuery({
    queryKey: ["ocr-citation-replacement", endpoint, runId, page],
    queryFn: ({ signal }) => api<PageText>(`${endpoint}/text?page=${page}`, { signal, cache: "no-store" }),
    enabled: validPage,
    retry: false,
  });
  return <div className="reader-citation-replacement">
    <Space wrap>
      <label>Replacement page{" "}
        <InputNumber min={1} max={pageCount ?? undefined} value={page} disabled={disabled} onChange={setPage} />
      </label>
      <Button disabled={disabled} onClick={cancel}>Cancel selection</Button>
    </Space>
    {validPage && <PickText key={page} {...props} query={current} what="page"
      text={current.data?.run?.id === runId ? current.data.blocks[0]?.text : undefined}
      changed={current.isSuccess && current.data.run?.id !== runId}
      segment={(start, end) => ({ page, start, end })} />}
  </div>;
}

/** Pick the passage by hand in a section (HTML, Markdown, spreadsheet rows) of the current reading. */
export function SectionReplacement({ initialBlock, ...props }: Props & { initialBlock?: string | null }) {
  const { code, label, version, runId, disabled, cancel } = props;
  const [block, setBlock] = useState<string | undefined>(initialBlock ?? undefined);
  const current = useQuery({
    queryKey: ["ocr-citation-replacement", code, label, version, runId, "sections"],
    queryFn: () => readerModel(code, label, version),
    retry: false,
  });
  const blocks = (current.data?.blocks ?? []).filter((b) => b.key && b.text.trim());
  return <div className="reader-citation-replacement">
    <Space wrap>
      <Select showSearch={{ optionFilterProp: "label" }} style={{ width: 360 }} aria-label="Section with the passage"
        placeholder="Choose the section" value={block} disabled={disabled || current.isPending} onChange={setBlock}
        options={blocks.map((b) => ({ value: b.key, label: b.text.replace(/\s+/g, " ").slice(0, 90) }))} />
      <Button disabled={disabled} onClick={cancel}>Cancel selection</Button>
    </Space>
    {block && <PickText key={block} {...props} query={current} what="section"
      text={current.data?.run?.id === runId ? blocks.find((b) => b.key === block)?.text : undefined}
      changed={current.isSuccess && current.data.run?.id !== runId}
      segment={(start, end) => ({ block, start, end })} />}
  </div>;
}

function PickText({ query, what, text, changed, segment, disabled, save, reload }: Props & {
  query: { isFetching: boolean; isError: boolean; isSuccess: boolean; error: Error | null; refetch: () => unknown };
  what: "page" | "section";
  text: string | undefined;
  changed: boolean;
  segment: (start: number, end: number) => ReviewSegment;
}) {
  const [picked, setPicked] = useState<{ start: number; end: number; preview: string }>();
  return <>
    {query.isFetching && <p role="status">Loading current {what} text…</p>}
    {query.error && <Alert type="error" title={query.error.message}
      action={<Button size="small" onClick={() => void query.refetch()}>Retry</Button>} />}
    {changed && <Alert type="warning" title="The current reading changed."
      action={<Button size="small" onClick={reload}>Back to citations</Button>} />}
    {query.isSuccess && !changed && !text && <p>No text is available on this {what}.</p>}
    {text && <>
      <p>Select the replacement passage in the current {what} text.</p>
      <Input.TextArea aria-label={`Current ${what} text`} readOnly rows={8} value={text}
        onSelect={({ currentTarget }) => {
          const { selectionStart, selectionEnd, value } = currentTarget;
          const preview = value.slice(selectionStart, selectionEnd);
          setPicked(preview.trim() ? {
            preview,
            start: mapTextareaOffset(text, value, selectionStart),
            end: mapTextareaOffset(text, value, selectionEnd),
          } : undefined);
        }} />
      {picked && <p className="reader-citation-selected">Selected replacement: <q>{picked.preview}</q></p>}
      <Button type="primary" disabled={disabled || !picked || query.isFetching || query.isError}
        onClick={() => { if (picked) save(segment(picked.start, picked.end)); }}>Use selected text</Button>
    </>}
  </>;
}
