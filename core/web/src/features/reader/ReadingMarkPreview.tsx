import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Alert, Button, Select, Space } from "antd";
import { api, ApiError } from "@caseorg/api-client/api";
import { conflictingMarks, reviewTarget, type Publication } from "./scanLineEdit";
import { storedMarkRuns, type StoredMarks } from "./scanMarkPreview";

export function markedText(runs: ReturnType<typeof storedMarkRuns>, start?: number, end?: number) {
  return runs(start, end).map(({ text, struck, underlined }, i) => {
    const content = underlined ? <u key={i}>{text}</u> : text;
    return struck ? <s key={i}>{content}</s> : content;
  });
}

type Preview = { text: string; marks: StoredMarks };

export function ReadingMarkPreview({ endpoint, choices, disabled, rejected, lineCount, suggestions, jump, clear }: {
  rejected?: Error;
  lineCount: number;
  suggestions: { line: number; word: number; text: string; kind: "struck" | "underlined" }[];
  jump: (line: number, suggestion?: number) => void;
  clear: (ids: number[]) => void;
  endpoint: string;
  choices: Publication;
  disabled: boolean;
}) {
  const check = useMutation({
    mutationFn: (draft: Publication) => api<Preview>(endpoint, {
      method: "POST", body: JSON.stringify({ ...draft, preview_marks: true }), cache: "no-store",
    }),
    gcTime: 0,
  });
  // A late response must never describe a newer edit or mark selection.
  const current = check.variables === choices;
  const error = rejected ?? (current ? check.error : null);
  const data = error instanceof ApiError && error.status === 422 ? error.data : undefined;
  const target = reviewTarget(data, lineCount, suggestions, choices.marks ?? []);
  const conflicts = conflictingMarks(data, lineCount, suggestions, choices.marks ?? []);
  const [picked, setPicked] = useState<{ choices: Publication; id: number }>();
  const selection = picked?.choices === choices && conflicts.includes(picked.id) ? picked.id : conflicts[0];
  const line = selection === undefined ? target?.line : suggestions[selection].line;
  const result = !error && current && check.data;
  return <section className="reader-review-controls" aria-label="Marking preview">
    {result
      ? <Button onClick={() => check.reset()}>Close preview</Button>
      : <Button disabled={disabled} loading={current && check.isPending}
          onClick={() => check.mutate(choices)}>Preview markings</Button>}
    {error && <Alert type="warning" role="alert" title={conflicts.length > 1 ? `${conflicts.length} conflicting marks` : error.message}
      description={line !== undefined && <Space wrap>
      {conflicts.length > 1 && <Select aria-label="Conflicting marks" disabled={disabled}
        style={{ width: 280, maxWidth: "100%" }} value={selection} onChange={(id) => setPicked({ choices, id })}
        options={conflicts.map((id) => {
          const hint = suggestions[id];
          const action = hint.kind === "struck" ? "Strike out" : "Underline";
          return { value: id, label: `Line ${hint.line + 1}, word ${hint.word + 1} · ${action} “${hint.text}”` };
        })} />}
      <Button size="small" disabled={disabled}
        onClick={() => jump(line, selection)}>Go to line {line + 1}</Button>
      {selection !== undefined && <Button size="small" disabled={disabled}
        onClick={() => clear([selection])}>Clear conflicting mark</Button>}
      {conflicts.length > 1 && <Button size="small" disabled={disabled}
        onClick={() => clear(conflicts)}>Clear all {conflicts.length} conflicting marks</Button>}
    </Space>} />}
    {result && <>
      <p role="status">Proposed reading with all markings. Nothing has been published.</p>
      <div className="reader-mark-preview">{markedText(storedMarkRuns(result.text, result.marks))}</div>
    </>}
  </section>;
}
