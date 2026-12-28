import { LeftOutlined, RightOutlined } from "@caseorg/ui/icons";
import { Alert, Button } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { AiBox } from "@caseorg/ui/shell/parts";
import { SuggestionChecks } from "../suggestions/SuggestionChecks";
import { suggestionDate, suggestionMissing, suggestionPlace, suggestionWho, type OrderSuggestion } from "./orderSuggestion";

/** What AI found in an order, one at a time under the list. Nothing is listed, dated or counted before Accept. */
export function OrderSuggestions({ code, rows, busy, onAccept, onEdit, onDismiss }: {
  code: string;
  rows: OrderSuggestion[];
  busy: boolean;
  onAccept: (s: OrderSuggestion) => void;
  onEdit: (s: OrderSuggestion) => void;
  onDismiss: (s: OrderSuggestion) => void;
}) {
  const [at, setAt] = useState(0);
  if (!rows.length) return null;
  const n = Math.min(at, rows.length - 1); // the next one moves up when one is decided
  const s = rows[n];
  const source = s.citations[s.citations.length - 1];
  const missing = suggestionMissing(s);
  return (
    <div className="req-ai">
      <AiBox
        title={<>
          Suggested by AI
          <span className="req-ai-count" role="status">{n + 1} of {rows.length}</span>
          {rows.length > 1 && <>
            <Button size="small" type="text" icon={<LeftOutlined aria-hidden />} aria-label="Previous suggestion" disabled={n === 0} onClick={() => setAt(n - 1)} />
            <Button size="small" type="text" icon={<RightOutlined aria-hidden />} aria-label="Next suggestion" disabled={n === rows.length - 1} onClick={() => setAt(n + 1)} />
          </>}
        </>}
        note={<>
          {s.payload.read_from ? "Read from" : "Found word for word in"}{" "}
          {source?.label
            ? <RefLink to={readerUrl(code, source.label, source.version, s.payload.page)}>{suggestionPlace(s)}</RefLink>
            : suggestionPlace(s)}
          <br />{suggestionWho(s)}{s.payload.goes_under && ` Goes under: ${s.payload.goes_under}.`}
        </>}
        actions={<>
          <Button type="primary" loading={busy} disabled={!!s.accept_blocked} onClick={() => (missing ? onEdit(s) : onAccept(s))}>
            {missing ? "Choose and accept…" : "Accept"}
          </Button>
          {!missing && <Button disabled={busy || !!s.accept_blocked} onClick={() => onEdit(s)}>Edit</Button>}
          <Button type="text" disabled={busy} onClick={() => onDismiss(s)}>Dismiss</Button>
        </>}
      >
        <p className="req-ai-short"><strong>{s.title}</strong> {suggestionDate(s)}</p>
        <blockquote className="req-quote">{s.payload.words}</blockquote>
        {s.payload.read_from && <Alert type="warning" showIcon title={`Read from ${s.payload.read_from.charAt(0).toLowerCase()}${s.payload.read_from.slice(1)}`} />}
        {s.accept_blocked ? <Alert type="warning" showIcon title={s.accept_blocked} /> : missing && <p className="req-ai-missing">{missing}</p>}
        <SuggestionChecks key={s.id} code={code} id={`proposal:${s.id}`} quiet />
      </AiBox>
    </div>
  );
}
