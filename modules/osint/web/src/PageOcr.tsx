import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { InvoiceSuggestions } from "@caseorg/ui/InvoiceSuggestions";
import { Failure } from "./controls";
import { submit } from "./data";

type Token = { text: string; box: number[]; mark?: string; confidence?: number | null };
type Check = {
  words: Token[];
  tables: { row: number; column: number; words: number[] }[][];
  fields: { name: string; value: { value: string; currency?: string }; words: number[] }[];
};
type Line = { text: string; words?: Token[]; x: number; y: number; width: number; height: number };
type Reading = { inspect?: boolean; lines: Line[] | null; preview_sha256?: string };

export function PageOcr({ id, path, digest, select }: {
  id: number; path: string; digest: string; select: (line: Line) => void;
}) {
  const client = useQueryClient();
  const queryKey = ["investigations", id, "ocr", path, digest];
  const reading = useQuery({ queryKey, gcTime: 0,
    queryFn: ({ signal }) => api<Reading>(path + "/text", { signal }) });
  const run = useMutation({
    mutationFn: () => submit<Reading>(path + "/text", "POST", { preview_sha256: digest }),
    onSuccess: data => {
      client.setQueryData(queryKey, data);
      void client.invalidateQueries({ queryKey: ["investigations", id], refetchType: "none" });
    },
  });
  const check = useMutation({
    gcTime: 0,
    mutationFn: (inspect: "fields" | number) => submit<Check>(path + "/text", "POST", { preview_sha256: digest, inspect }),
  });
  if (reading.isError) return <Failure error={reading.error} retry={() => void reading.refetch()} />;
  if (!reading.data) return null;
  if (!reading.data.lines) return <>
    <button className="secondary" disabled={run.isPending} onClick={() => run.mutate()}>
      {run.isPending ? "Recognizing text…" : "Recognize text locally"}
    </button>
    <p className="muted">English and Korean OCR adds this page to local search and checks active alerts.</p>
    {run.isError && <Failure error={run.error} />}
  </>;
  const stale = reading.data.preview_sha256 !== digest;
  const result = stale ? undefined : check.data;
  function locate(ids: number[]) {
    const words = ids.map(i => result?.words[i]).filter((w): w is Token => !!w);
    if (!words.length) return;
    const x = Math.min(...words.map(w => w.box[0]));
    const y = Math.min(...words.map(w => w.box[1]));
    select({ x, y, text: words.map(w => w.text).join(" "),
      width: Math.max(...words.map(w => w.box[2])) - x, height: Math.max(...words.map(w => w.box[3])) - y });
  }
  return <section className="page-ocr">
    <h3>Recognized text · OCR</h3>
    <p>{stale ? "The page rendering changed. Select an area manually." :
      "Select a line and check its image before citing. Recognition can make mistakes. Only the image selection goes into the report."}</p>
    {!stale && reading.data.inspect && <button className="secondary" disabled={check.isPending}
      onClick={() => check.mutate("fields")}>Check tables and invoice fields</button>}
    {check.isPending && <p role="status">Checking the image…</p>}
    {check.isError && <Failure error={check.error} />}
    {result && check.variables === "fields" && <>
      <InvoiceSuggestions fields={result.fields} locate={field => locate(field.words)} />
      {result.tables.map((table, i) => <details key={i}><summary>Possible table {i + 1}</summary>
        {table.map((cell, j) => <button className="quiet" key={j} onClick={() => locate(cell.words)}>
          Row {cell.row + 1}, column {cell.column + 1} · {cell.words.map(n => result.words[n].text).join(" ")}
        </button>)}</details>)}
      {!result.fields.length && !result.tables.length && <p>No table or invoice fields found.</p>}
    </>}
    <div>{reading.data.lines.map((line, index) => <div key={index}>
      <button className="quiet" disabled={stale} onClick={() => select(line)}>
        {line.words?.length ? line.words.map((word, i) => <span key={i}>
          {i > 0 && " "}{word.confidence == null || word.confidence < .85 ? <mark>{word.text}</mark> : word.text}
          {word.mark && <small> (possibly {word.mark === "struck" ? "struck out" : "underlined"})</small>}
        </span>) : line.text}
      </button>
      {!stale && reading.data.inspect && <button className="quiet" disabled={check.isPending}
        onClick={() => check.mutate(index)}>Read line again</button>}
      {result && check.variables === index && <p>Second reading · {result.words.map(w => w.text).join(" ") || "No text found"}</p>}
    </div>)}</div>
  </section>;
}
