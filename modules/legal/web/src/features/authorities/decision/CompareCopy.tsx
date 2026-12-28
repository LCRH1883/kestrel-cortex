import { HistoryOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Form, Input, Modal, Skeleton } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import type { AuthorityDetail, Pinpoint } from "../types";
import { comparePin, decidePin, type CopyComparison } from "./citing";
import { isParagraphNumber } from "./decisionKeys";
import { QuoteCheckLine } from "./QuoteCheckLine";
import "./decision.css";

export const toCompare = (a: AuthorityDetail) => a.pinpoints.filter((p) => p.copy_state === "older_copy" && p.copy_ask);
const upper = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const name = (p: Pinpoint) => p.label.replace(/^paras\./, "paragraphs").replace(/^para\./, "paragraph").replace(/^p\./, "page").replace(/^pp\./, "pages");

/** "1 pinpoint still points to version 1. Compare paragraph 9." One at a time until none is left. */
export function OlderCopyNotice({ code, a }: { code: string; a: AuthorityDetail }) {
  const [open, setOpen] = useState<Pinpoint>();
  const pins = toCompare(a);
  const versions = new Set(pins.map((p) => p.source?.version));
  const which = versions.size === 1 ? `version ${[...versions][0]}` : "an earlier version";
  return (
    <>
      {pins.length > 0 && (
        <p className="dt-older" role="status">
          <HistoryOutlined aria-hidden />
          <span>
            <b>{pins.length === 1 ? `1 pinpoint still points to ${which}.` : `${pins.length} pinpoints still point to ${which}.`}</b>{" "}
            Look at both copies and choose.{" "}
            <Button type="link" size="small" className="au-inline-btn" onClick={() => setOpen(pins[0])}>Compare {name(pins[0])}</Button>
          </span>
        </p>
      )}
      {open && <CompareCopy key={open.id} code={code} pin={open} onClose={() => setOpen(undefined)} />}
    </>
  );
}

/** Both passages side by side: use the new copy, or keep the old one. */
export function CompareCopy({ code, pin, onClose }: { code: string; pin: Pinpoint; onClose: () => void }) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const q = useQuery({ queryKey: ["pinpoint-copy", code, pin.id, pin.source?.anchor_id], queryFn: () => comparePin(code, pin.id), gcTime: 0, retry: false });
  const c = q.data;
  const [number, setNumber] = useState({ start: "", end: "" });
  const [bad, setBad] = useState(false);
  const ask = !!c && pin.kind === "para" && !!c.new.text && !c.new.start;
  const decide = useMutation({
    mutationFn: (action: "use_new" | "keep_old") => decidePin(code, c!, action, number.start.trim(), number.end.trim()),
    onSuccess: (_, action) => {
      void qc.invalidateQueries({ queryKey: ["authority", code] });
      // Named, because the next dialog may already be open under this message.
      const one = !pin.end || pin.end === pin.start;
      message.success(action === "use_new" ? `${upper(name(pin))} now ${one ? "points" : "point"} to the new copy` : `${upper(name(pin))} ${one ? "stays" : "stay"} on the old copy`);
      onClose();
    },
    onError: (e: Error) => message.error(e.message),
  });
  function useNew() {
    const wrong = ask && (!isParagraphNumber(number.start) || (!!number.end.trim() && !isParagraphNumber(number.end)));
    setBad(wrong);
    if (!wrong) decide.mutate("use_new");
  }
  return (
    <Modal open width={860} title={`Compare ${name(pin)} in both copies`} onCancel={onClose} footer={
      <>
        <Button disabled={!c || decide.isPending} onClick={() => decide.mutate("keep_old")}>Keep the old one</Button>
        <Button type="primary" disabled={!c?.can_move} loading={decide.isPending && decide.variables === "use_new"} onClick={useNew}>Use the new copy</Button>
      </>
    }>
      {q.isPending && <Skeleton active />}
      {q.isError && <Alert type="error" title="Could not compare the copies" description={q.error.message} />}
      {c && (
        <>
          <p>{foundWords(c, pin)}</p>
          <div className="dt-compare">
            <Side code={code} side={c.old} title={`Version ${c.old.version}, where it points now`} />
            <Side code={code} side={c.new} title={`Version ${c.new.version}, the new copy`} />
          </div>
          {ask && c.can_move && (
            <Form layout="vertical" className="dt-compare-number">
              <Form.Item label="Paragraph number in the new copy" htmlFor="dt-new-number" validateStatus={bad ? "error" : undefined}
                help={bad ? "Type one number, such as 10." : undefined}>
                <Input id="dt-new-number" className="au-w-year" autoComplete="off" value={number.start}
                  onChange={(e) => { setNumber({ ...number, start: e.target.value }); setBad(false); }} />
              </Form.Item>
              {pin.end && pin.end !== pin.start && (
                <Form.Item label="To" htmlFor="dt-new-number-to">
                  <Input id="dt-new-number-to" className="au-w-year" autoComplete="off" value={number.end}
                    onChange={(e) => { setNumber({ ...number, end: e.target.value }); setBad(false); }} />
                </Form.Item>
              )}
            </Form>
          )}
          {c.quote_check && (
            <div className="dt-compare-quote">
              <p className="au-sub">Your quotation and the new copy</p>
              <QuoteCheckLine check={c.quote_check} where="the new copy’s passage" />
            </div>
          )}
          {c.found === "same_number" && pin.verified_on && c.can_move && (
            <p className="au-sub">You checked the old words. With the new copy the pinpoint says “Not checked against the text” until you check it again.</p>
          )}
          {!c.can_move && c.new.text && <p className="au-sub">Another case that uses this pinpoint cannot open the new copy, so it stays where it is.</p>}
        </>
      )}
    </Modal>
  );
}

function foundWords(c: CopyComparison, pin: Pinpoint): string {
  if (c.found === "missing") return "The app did not find this passage in the new copy. Your pinpoint can stay on the old one.";
  if (c.found === "several") return "These words stand in several places in the new copy, so the app cannot tell which one is meant. Your pinpoint can stay on the old one, or cite the right place again.";
  if (c.found === "same_number") return `The new copy has different words under ${name(pin)}.`;
  if (pin.kind === "page") return "The new copy has the same words.";
  if (!c.new.start) return "The new copy has the same words, but the app is not sure of their paragraph number there. Look at the copy and type it.";
  const now = c.new.end ? `paragraphs ${c.new.start}–${c.new.end}` : `paragraph ${c.new.start}`;
  return now === name(pin) ? "The new copy has the same words under the same number." : `The new copy has the same words, now as ${now}. “Use the new copy” changes the number too.`;
}

function Side({ code, side, title }: { code: string; side: CopyComparison["old"]; title: string }) {
  return (
    <section aria-label={title}>
      <h4>{title}</h4>
      {side.text ? <blockquote className="dt-compare-text" tabIndex={0}>{side.text}</blockquote> : <p className="muted">No single place found.</p>}
      <RefLink to={readerUrl(code, side.label, side.version, side.page)}>{side.page ? `Open page ${side.page} in the reader` : "Open the copy in the reader"}</RefLink>
    </section>
  );
}
