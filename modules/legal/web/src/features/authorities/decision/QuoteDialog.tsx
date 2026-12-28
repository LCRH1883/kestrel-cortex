import { Button, Modal } from "antd";
import { useLayoutEffect, useRef, useState } from "react";
import { type Cited, citedWords, quoteText, shorten } from "./decisionKeys";
import type { DecisionPiece } from "./types";

/**
 * Copy a quotation without having selected words first. The highlighted words are what is copied, and the box says so:
 * a paragraph can run on into the next heading or the signatures, which must not go along unseen.
 */
export function QuoteDialog({ range, cited, onCopy, onClose }: {
  range: DecisionPiece[];
  cited: Cited;
  onCopy: (words: string) => void;
  onClose: () => void;
}) {
  const box = useRef<HTMLTextAreaElement>(null);
  const [{ text, to }] = useState(() => quoteText(range));
  const [marked, setMarked] = useState({ from: 0, to });
  const words = text.slice(marked.from, marked.to).trim();
  const highlight = () => {
    box.current?.focus();
    box.current?.setSelectionRange(0, to);
    if (box.current) box.current.scrollTop = 0;
  };
  const read = () => box.current && setMarked({ from: box.current.selectionStart, to: box.current.selectionEnd });
  useLayoutEffect(() => { highlight(); }, []); // eslint-disable-line react-hooks/exhaustive-deps -- once, when it opens
  return (
    <Modal open title={`Copy a quotation from ${citedWords(cited).toLowerCase()}`} onCancel={onClose} destroyOnHidden
      afterOpenChange={(open) => open && highlight()}
      footer={<>
        <Button onClick={onClose}>Cancel</Button>
        <Button type="primary" disabled={!words} onClick={() => onCopy(words)}>Copy highlighted words</Button>
      </>}>
      <p id="dt-quote-help">Only the highlighted words are copied. Change the highlight to leave out a heading or a signature.</p>
      <textarea ref={box} className="dt-quote-box" readOnly value={text} rows={10} aria-label="Words of the decision"
        aria-describedby="dt-quote-help dt-quote-now" onSelect={read} />
      <p id="dt-quote-now" className="au-sub" aria-live="polite">
        {words ? <>Copies “{shorten(words)}” and the citation.</> : "Highlight the words to copy."}
      </p>
    </Modal>
  );
}
