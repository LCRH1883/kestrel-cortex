import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Checkbox, Form, Input, Radio } from "antd";
import { useEffect, useState } from "react";
import type { AuthorityDetail } from "../types";
import { NO_USE, UseFields, type UseValue } from "../UseFields";
import { checkQuote, saveCite, type CitePlace, type PlaceBody } from "./citing";
import { isNumbered, isParagraphNumber, numberOf, placeOf, reportPage, runOn, shorten, type Typed } from "./decisionKeys";
import { QuoteCheckLine } from "./QuoteCheckLine";
import { useDecision } from "./types";
import "./decision.css";

const MAX_QUOTE = 1000;

/** Cite a place in the decision: what it stands for in your words, and optionally where you use it. One save. */
export function CiteForm({ code, a, place, typed, onPin, onDone, onCancel }: {
  code: string;
  a: AuthorityDetail;
  place: CitePlace;
  /** Numbers a person typed for paragraphs the app was not sure of. */
  typed: Typed;
  /** Use a pinpoint that is already there instead of saving a second one. */
  onPin: (id: number) => void;
  onDone: () => void;
  onCancel: () => void;
}) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const text = useDecision(code, a.id);
  const pieces = text.data?.pages.flatMap((p) => p.paragraphs) ?? [];
  const numbered = isNumbered(place.from) && isNumbered(place.to);
  const range = place.to.key !== place.from.key;
  const [kind, setKind] = useState(numbered ? place.kind : "page");
  const [para, setPara] = useState({ start: numberOf(place.from, typed), end: range ? numberOf(place.to, typed) : "" });
  const [page, setPage] = useState({ start: "", end: "" }); // never filled in: the PDF's own page is not the report's
  const [words, setWords] = useState("");
  const tooLong = (place.words?.text.length ?? 0) > MAX_QUOTE;
  const [quote, setQuote] = useState(tooLong ? "" : place.words?.text ?? "");
  const [use, setUse] = useState<UseValue>(NO_USE);
  const [checked, setChecked] = useState(false);
  const [tried, setTried] = useState(false);

  const byPage = kind === "page";
  const at = byPage ? page : para;
  const setAt = byPage ? setPage : setPara;
  const from = byPage ? null : placeOf(para.start, place.from, pieces, typed);
  const to = byPage || !para.end.trim() ? null : placeOf(para.end, range ? place.to : undefined, pieces, typed);
  const problem = (value: string, found: object | null, required: boolean) => {
    const n = value.trim();
    if (!n) return required ? `Type the ${byPage ? "page" : "paragraph"} number.` : "";
    if (!isParagraphNumber(n)) return byPage ? "Type one number, such as 410." : "Type one number, such as 15.";
    return byPage || found ? "" : `The app did not find paragraph ${n} for certain.`;
  };
  const badStart = problem(at.start, from, true), badEnd = problem(at.end, to, false);
  const passage = pieces.find((p) => p.key === from?.key) ?? place.from;

  const body: PlaceBody = {
    version: place.copy.version, run_id: place.runId, kind,
    from_key: byPage ? place.from.key : from?.key ?? "", to_key: byPage ? place.to.key : to?.key ?? from?.key ?? "",
    words: byPage ? place.words?.at ?? null : null, quote: quote.trim(),
  };
  const asked = useSettled(JSON.stringify(body));
  const comparable = !!body.quote && (byPage || (!badStart && !badEnd)) && asked === JSON.stringify(body);
  const check = useQuery({
    queryKey: ["quote-check", code, a.id, asked],
    queryFn: () => checkQuote(code, a.id, JSON.parse(asked) as PlaceBody),
    enabled: comparable,
    retry: false,
  });
  const where = byPage ? (place.words ? "the words you selected" : "this passage") : `paragraph${para.end.trim() ? "s" : ""} ${para.start}${para.end.trim() && `–${para.end}`}`;

  const already = byPage ? undefined : a.pinpoints.find((p) => p.kind === "para" && p.start === para.start.trim()
    && (p.end === p.start ? "" : p.end) === (para.end.trim() === para.start.trim() ? "" : para.end.trim()));
  const save = useMutation({
    mutationFn: () => saveCite(code, a.id, {
      ...body, start: at.start.trim(), end: at.end.trim(), typed: byPage || !!from?.typed || !!to?.typed, proposition: words.trim(), checked,
      claim: use.claim ?? "", argument_id: use.argument ?? null, role: use.role, note: use.claim ? use.note : "",
    }),
    onSuccess: (r) => {
      for (const key of [["authority", code], ["authorities", code], ["brief", code]]) void qc.invalidateQueries({ queryKey: key });
      message.success(r.use_id ? `Saved and cited in ${code}` : "Pinpoint saved");
      onDone();
    },
    onError: (e: Error) => message.error(e.message),
  });
  const starts = reportPage(a.reporter_citation);
  const first = place.from.parts[0]?.page;

  return (
    <Form layout="vertical" className="u5-form" onFinish={() => {
      setTried(true);
      if (!badStart && !badEnd && words.trim()) save.mutate();
    }}>
      <h3 className="dt-check-title">{place.words ? "Cite the selected words" : range ? "Cite these paragraphs" : "Cite this paragraph"}</h3>
      <blockquote className="dt-check-words">
        {shorten(byPage && place.words ? place.words.text : passage.parts.map((p) => runOn(p.text)).join(" "), 200)}
      </blockquote>
      {already && (
        <div className="dt-already">
          <p>You already have a pinpoint here: “{shorten(already.proposition, 120)}”</p>
          <Button size="small" onClick={() => onPin(already.id)}>Use that pinpoint</Button>
        </div>
      )}
      <Form.Item label="By" extra={numbered ? undefined : "This text has no paragraph number, so it is cited by page."}>
        <Radio.Group aria-label="Cite by" value={kind} onChange={(e) => setKind(e.target.value)}
          options={[{ value: "para", label: "Paragraph", disabled: !numbered }, { value: "page", label: "Page" }]} />
      </Form.Item>
      <div className="au-form-row">
        <Form.Item label={byPage ? "Page printed in the report" : "From"} htmlFor="dt-cite-from" validateStatus={badStart && (tried || at.start) ? "error" : undefined}
          help={(tried || at.start) && badStart ? badStart : undefined}>
          <Input id="dt-cite-from" className="au-w-year" autoComplete="off" value={at.start} onChange={(e) => setAt({ ...at, start: e.target.value })} />
        </Form.Item>
        <Form.Item label="To (optional)" htmlFor="dt-cite-to" validateStatus={badEnd ? "error" : undefined} help={badEnd || undefined}>
          <Input id="dt-cite-to" className="au-w-year" autoComplete="off" value={at.end} onChange={(e) => setAt({ ...at, end: e.target.value })} />
        </Form.Item>
      </div>
      {byPage && (starts || (first && place.copy.kind === "pdf")) && (
        <p className="au-sub">
          {starts && `The citation says the report starts at page ${starts}. `}
          {first && place.copy.kind === "pdf" && `The PDF’s own page ${first} may be a different number.`}
        </p>
      )}
      <Form.Item label="What it stands for, in your own words" htmlFor="dt-cite-words" required
        validateStatus={tried && !words.trim() ? "error" : undefined} help={tried && !words.trim() ? "Say what it stands for." : undefined}>
        <Input.TextArea id="dt-cite-words" autoFocus rows={3} maxLength={5000} value={words} onChange={(e) => setWords(e.target.value)} />
      </Form.Item>
      <Form.Item label="Quotation (optional)" htmlFor="dt-cite-quote"
        extra={tooLong ? `The selected words are longer than ${MAX_QUOTE.toLocaleString("en-CA")} characters, so they are not filled in.` : undefined}>
        <Input.TextArea id="dt-cite-quote" rows={3} maxLength={MAX_QUOTE} value={quote} onChange={(e) => setQuote(e.target.value)} />
      </Form.Item>
      <div role="status" className="dt-quote-check">
        {comparable && check.data && <QuoteCheckLine check={check.data} where={where} onUseSource={setQuote} />}
        {comparable && check.isError && <p className="au-sub">The quotation could not be compared: {check.error.message}</p>}
      </div>
      <UseFields code={code} value={use} onChange={setUse} optional />
      <Form.Item>
        <Checkbox checked={checked} onChange={(e) => setChecked(e.target.checked)}>I checked this against the official text</Checkbox>
      </Form.Item>
      <div className="u5-form-actions">
        <Button type="primary" htmlType="submit" loading={save.isPending}>{use.claim ? `Save and cite in ${code}` : "Save pinpoint"}</Button>
        <Button onClick={onCancel}>Cancel</Button>
      </div>
    </Form>
  );
}

/** The value once it has not changed for half a second. */
function useSettled(value: string): string {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setSettled(value), 500);
    return () => clearTimeout(t);
  }, [value]);
  return settled;
}
