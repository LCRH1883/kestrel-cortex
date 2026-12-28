import { useMutation } from "@tanstack/react-query";
import { CheckOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Modal } from "antd";
import { useRef, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { besides, byWarning, hasWarning, LEVEL_WORDS } from "./checkWords";
import {
  acceptItems, acceptResult, allTicked, countWords, tickable, tickAll, tickedRows, type AcceptOutcome, type AcceptResult,
} from "./tickedRows";
import type { SuggestionRow } from "./suggestionWords";

/**
 * Accepting several at once: tick everything on screen that may be accepted together, then accept it after one look at
 * the whole list. The server accepts each one by itself; what it refuses stays waiting and is named here with the reason.
 * The page places the parts: the heading's tick box, the bar at the foot of the list and the result above it.
 */
export function useAcceptSeveral({ code, rows, ticked, setTicked, onDone }: {
  code: string;
  rows: SuggestionRow[];
  ticked: ReadonlySet<string>;
  setTicked: (keys: Set<string>) => void;
  onDone: () => void;
}) {
  const [asking, setAsking] = useState<SuggestionRow[] | null>(null);
  const [result, setResult] = useState<AcceptResult | null>(null);
  const list = useRef<HTMLDivElement>(null);
  const accept = useMutation({
    mutationFn: (sent: SuggestionRow[]) => api<AcceptOutcome>(`proceedings/${encodeURIComponent(code)}/inbox/suggestions/accept`, {
      method: "POST",
      body: JSON.stringify({ items: acceptItems(sent) }),
    }),
    onSuccess: (outcome, sent) => {
      setResult(acceptResult(sent, outcome));
      setTicked(new Set());
      setAsking(null);
    },
    onSettled: onDone, // Some may have been accepted before an error.
  });
  const can = tickable(rows);
  const chosen = tickedRows(rows, ticked);
  const { look, clear } = byWarning(asking ?? []);
  const leaveOut = (key: string) => {
    const rest = (asking ?? []).filter((r) => r.key !== key);
    setAsking(rest.length ? rest : null);
    setTicked(new Set([...ticked].filter((k) => k !== key)));
    list.current?.focus(); // The button just used is gone with its row.
  };
  return {
    /** Some rows cannot be ticked. */
    some: can.length > 0 && can.length < rows.length,
    /** "Select all" leaves some rows out. */
    skips: can.some(hasWarning),
    all: { ...allTicked(rows, ticked), onChange: (on: boolean) => setTicked(tickAll(rows, on, ticked)) },
    result: result && (
        <Alert
          type={result.refused.length ? "warning" : "success"}
          showIcon
          closable
          onClose={() => setResult(null)}
          title={result.text}
          description={result.refused.length > 0 && (
            <ul className="sgi-refused">
              {result.refused.map((r) => <li key={r.key}>{r.title}: {r.reason}</li>)}
            </ul>
          )}
        />
    ),
    bar: (
      <>
        {chosen.length > 0 && (
          <div className="bulk-bar" role="group" aria-label="Selected suggestions">
            <span className="num">{chosen.length} selected</span>
            <Button type="text" icon={<CheckOutlined aria-hidden />} onClick={() => { accept.reset(); setResult(null); setAsking(chosen); }}>
              Accept {chosen.length} selected
            </Button>
            <Button type="text" onClick={() => setTicked(new Set())}>Clear</Button>
          </div>
        )}
        <Modal
          open={!!asking}
          title={`Accept ${countWords(asking?.length ?? 0)}?`}
          okText={`Accept ${asking?.length ?? ""}`.trim()}
          confirmLoading={accept.isPending}
          onOk={() => asking && accept.mutate(asking)}
          onCancel={() => !accept.isPending && setAsking(null)}
        >
          <div className="sgi-asking" ref={list} tabIndex={-1}>
            {look.length > 0 && (
              <section aria-labelledby="sgi-look">
                <h3 id="sgi-look">
                  {look.length === 1 ? "Look at this one first" : "Look at these first"} <span className="sgi-quiet num">{look.length}</span>
                </h3>
                <ul>
                  {look.map((r) => (
                    <li key={r.key} className="sgi-warned">
                      <WarningOutlined aria-hidden />
                      <div>
                        <div><span className="sgi-quiet">{r.kind_label}:</span> {r.title}</div>
                        {r.checks?.first && (
                          <div className="sgi-quiet">
                            <span className="sr-only">{LEVEL_WORDS.warning}: </span><strong>{r.checks.first.short}</strong> {r.checks.first.text}
                          </div>
                        )}
                        {besides(r.checks) && <div className="sgi-quiet">{besides(r.checks)}</div>}
                        <Button type="link" size="small" aria-label={`Leave this one out: ${r.title}`} disabled={accept.isPending} onClick={() => leaveOut(r.key)}>
                          Leave this one out
                        </Button>
                      </div>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {clear.length > 0 && (
              <section aria-labelledby="sgi-clear">
                <h3 id="sgi-clear">No warnings <span className="sgi-quiet num">{clear.length}</span></h3>
                <ul>
                  {clear.map((r) => <li key={r.key}><span className="sgi-quiet">{r.kind_label}:</span> {r.title}</li>)}
                </ul>
              </section>
            )}
          </div>
          <p className="sgi-quiet">Each one is added to the case as it is suggested. There is no Undo for all of them together.</p>
          {accept.isError && <Alert type="error" showIcon title={`Not finished: ${accept.error.message} Check the list to see what is still waiting.`} />}
        </Modal>
      </>
    ),
  };
}
