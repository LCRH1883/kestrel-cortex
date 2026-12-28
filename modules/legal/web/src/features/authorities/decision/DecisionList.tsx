import { CopyOutlined, EditOutlined, FileTextOutlined, PushpinOutlined } from "@caseorg/ui/icons";
import { App, Button } from "antd";
import { useCallback, useEffect, useImperativeHandle, useRef, useState, type HTMLAttributes, type KeyboardEvent, type Ref } from "react";
import { useNavigate } from "react-router-dom";
import { readerUrl } from "@caseorg/ui/links/urls";
import { copyText } from "@caseorg/ui/menus/copy";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import type { CitePlace } from "./citing";
import { citationClip, copyClip, quotationClip } from "./copyCitation";
import { type Cited, citedWords, citeOf, FEW_TO_CHECK, fits, isNumbered, MAX_PARTS, nextKey, rangeOf, type Typed } from "./decisionKeys";
import { DecisionPieceView } from "./DecisionPieceView";
import { QuoteDialog } from "./QuoteDialog";
import { selectedIn, type Selected } from "./selection";
import { formatParagraphs, type DecisionAnswer, type DecisionPiece } from "./types";

export interface DecisionListHandle {
  /** Bring a paragraph into view, mark it, and put the keyboard on its number. */
  goTo: (key: string) => void;
}

/** The numbered text. The numbers are one tab stop: arrows move, Shift extends to a range, Enter opens the menu. */
export function DecisionList({ code, authorityId, answer, pieces, typed, hasMore, onMore, onLast, onCheck, onCite, onPin, ref }: {
  code: string;
  authorityId: number;
  answer: DecisionAnswer;
  pieces: DecisionPiece[];
  typed: Typed;
  hasMore: boolean;
  onMore: () => void;
  /** End: load what is left, then go to the last number. */
  onLast: () => void;
  onCheck: (p: DecisionPiece) => void;
  onCite: (at: Pick<CitePlace, "from" | "to" | "kind" | "words">) => void;
  onPin: (id: number) => void;
  ref: Ref<DecisionListHandle>;
}) {
  const { message } = App.useApp();
  const navigate = useNavigate();
  const menu = useContextMenuAt();
  const root = useRef<HTMLDivElement>(null);
  /** The chosen paragraphs: from where Shift started to where the keyboard is. */
  const [chosen, setChosen] = useState<{ from: string; to: string } | null>(null);
  const [selected, setSelected] = useState<Selected | null>(null);
  const [quoting, setQuoting] = useState<{ range: DecisionPiece[]; cited: Cited } | null>(null);
  const goingTo = useRef<string | null>(null);
  const copy = answer.copy!;
  const numbered = answer.state !== "none";
  const stop = chosen?.to ?? pieces.find(isNumbered)?.key;
  const inRange = new Set(chosen ? rangeOf(pieces, chosen.from, chosen.to).map((p) => p.key) : []);
  const pins = new Map(answer.pins.flatMap((p) => p.keys.map((k) => [k, p.id] as const)));
  const numberAt = (key: string) => root.current?.querySelector<HTMLElement>(`[data-number="${key}"]`);

  useImperativeHandle(ref, () => ({ goTo: (key) => { goingTo.current = key; setChosen({ from: key, to: key }); } }), []);
  // A paragraph asked for may arrive with the next part of the text: go there once it is drawn.
  useEffect(() => {
    const el = goingTo.current && numberAt(goingTo.current);
    if (!el) return;
    goingTo.current = null;
    el.closest(".dt-piece")?.scrollIntoView({ block: "center" });
    el.focus({ preventScroll: true });
  });

  useEffect(() => {
    let down = false;
    const read = () => { if (!down) setSelected(root.current && selectedIn(root.current)); };
    const press = () => { down = true; };
    const release = () => { down = false; setTimeout(read); };
    document.addEventListener("selectionchange", read);
    document.addEventListener("pointerdown", press);
    document.addEventListener("pointerup", release);
    document.addEventListener("pointercancel", release);
    return () => {
      document.removeEventListener("selectionchange", read);
      document.removeEventListener("pointerdown", press);
      document.removeEventListener("pointerup", release);
      document.removeEventListener("pointercancel", release);
    };
  }, []);

  function copyCited(cited: Cited, words?: string) {
    const asked = formatParagraphs(code, authorityId, cited);
    void copyClip(message, asked.then((c) => (words ? quotationClip(words, c) : citationClip(c))),
      words ? "Quotation and citation copied" : "Citation copied")
      .then(async (ok) => { if (ok) for (const w of (await asked).warnings) message.warning(w); });
  }

  function extend(to: string) {
    const from = chosen?.from ?? to;
    if (fits(rangeOf(pieces, from, to))) setChosen({ from, to });
    else message.info(`A range can have at most ${MAX_PARTS} pieces of text`);
  }

  function itemsFor(range: DecisionPiece[]): ContextMenuItem[] {
    const cited = citeOf(range, typed);
    const why = "why" in cited ? { disabled: true, reason: cited.why } : {};
    const only = range.length === 1 ? range[0] : undefined;
    return [
      { key: "pin", label: `Cite in ${code}…`, icon: <PushpinOutlined />, ...why, onSelect: () => onCite({ from: range[0], to: range[range.length - 1], kind: "para" }) },
      { key: "cite", label: "Copy citation", icon: <CopyOutlined />, ...why, onSelect: () => "start" in cited && copyCited(cited) },
      { key: "quote", label: "Copy quotation with citation…", icon: <CopyOutlined />, ...why,
        onSelect: () => "start" in cited && setQuoting({ range, cited }) },
      { type: "divider" },
      ...(only?.state === "check"
        ? [{ key: "check", label: typed[only.key] ? "Change the number…" : "Check number…", icon: <EditOutlined />, onSelect: () => onCheck(only) }]
        : []),
      { key: "reader", label: "Open in the reader", icon: <FileTextOutlined />,
        onSelect: () => navigate(readerUrl(code, copy.label, copy.version, range[0]?.page)) },
    ];
  }

  /** The chosen range when this number is in it, else this paragraph alone. */
  const rangeAt = (key: string) => (inRange.size > 1 && inRange.has(key) ? pieces.filter((p) => inRange.has(p.key)) : rangeOf(pieces, key, key));

  function onNumber(key: string, button: HTMLElement, shift: boolean) {
    if (shift && chosen) return extend(key);
    const range = rangeAt(key);
    if (range.length === 1) setChosen({ from: key, to: key });
    if (range.length === 1 && range[0].state === "check" && !typed[key]) onCheck(range[0]);
    else menu.openAtButton(button, itemsFor(range));
  }

  function onKey(e: KeyboardEvent, key: string) {
    if (e.altKey || e.metaKey || e.ctrlKey) return;
    if (e.key === "Escape" && chosen && chosen.from !== chosen.to) {
      e.stopPropagation();
      return setChosen({ from: key, to: key });
    }
    if (e.key === "End" && hasMore && !e.shiftKey) {
      e.preventDefault();
      return onLast();
    }
    const to = nextKey(pieces, key, e.key);
    if (!to) return;
    e.preventDefault();
    if (to === key && hasMore) return onMore();
    if (e.shiftKey) {
      if (!chosen) setChosen({ from: key, to: key });
      extend(to);
    } else setChosen({ from: to, to });
    const el = numberAt(to);
    el?.focus({ preventScroll: true });
    el?.closest(".dt-piece")?.scrollIntoView({ block: "nearest" });
  }

  // The rows are drawn again only when something about them changes, so they call the newest handlers through a ref.
  const now = useRef({ onNumber, onKey, onPin, itemsFor, rangeAt, menu });
  now.current = { onNumber, onKey, onPin, itemsFor, rangeAt, menu };
  const numberProps = useCallback((key: string): HTMLAttributes<HTMLElement> => ({
    onContextMenu: (e) => now.current.menu.bind(() => now.current.itemsFor(now.current.rangeAt(key))).onContextMenu(e),
    onKeyDown: (e) => {
      now.current.menu.bind(() => now.current.itemsFor(now.current.rangeAt(key))).onKeyDown(e);
      if (!e.defaultPrevented) now.current.onKey(e, key);
    },
  }), []);
  const pressNumber = useCallback((key: string, button: HTMLElement, shift: boolean) => now.current.onNumber(key, button, shift), []);
  const pressPin = useCallback((id: number) => now.current.onPin(id), []);

  const chips = (answer.counts?.check ?? 0) <= FEW_TO_CHECK;
  let page: number | null = null;
  const rows = pieces.map((p, i) => {
    const newPage = p.page !== null && p.page !== page;
    page = p.parts.at(-1)?.page ?? page;
    const row = (
      <DecisionPieceView key={p.key} piece={p} copy={copy} numbered={numbered} typed={typed[p.key] ?? ""} chosen={inRange.has(p.key)}
        stop={p.key === stop} chip={chips} pin={pins.get(p.key)} newPage={newPage} numberProps={numberProps} onNumber={pressNumber} onPin={pressPin} />
    );
    // The names, dates and counsel before the first number are there to open, not in the way.
    return numbered && i === 0 && p.state === "text"
      ? <details key={p.key} className="dt-before"><summary>Text before the first paragraph number</summary>{row}</details> : row;
  });

  return (
    <div ref={root} className="dt-text" role="group" aria-label="Text of the decision">
      {rows}
      {selected && <SelectionBar selected={selected} pieces={pieces} typed={typed}
        code={code} onCite={onCite} onWords={() => copyText(message, selected.words, "Words")} onCited={(c) => copyCited(c, selected.words)} onCheck={onCheck} />}
      {quoting && (
        <QuoteDialog range={quoting.range} cited={quoting.cited} onClose={() => { setQuoting(null); goingTo.current = stop ?? null; }}
          onCopy={(words) => { copyCited(quoting.cited, words); setQuoting(null); goingTo.current = stop ?? null; }} />
      )}
      {menu.menu}
    </div>
  );
}

/** Beside selected words: cite them, or copy exactly those, alone or with the citation of the paragraphs they are in. */
function SelectionBar({ code, selected, pieces, typed, onCite, onWords, onCited, onCheck }: {
  code: string;
  selected: Selected;
  pieces: DecisionPiece[];
  typed: Typed;
  onCite: (at: Pick<CitePlace, "from" | "to" | "kind" | "words">) => void;
  onWords: () => void;
  onCited: (c: Cited) => void;
  onCheck: (p: DecisionPiece) => void;
}) {
  const ends = [selected.from, selected.to].map((k) => pieces.find((p) => p.key === k));
  const [from, to] = ends;
  const tooMany = from && to ? !fits(pieces.slice(pieces.indexOf(from), pieces.indexOf(to) + 1)) : false;
  const numbered = ends.every((p) => p && isNumbered(p));
  const cited = numbered ? citeOf(rangeOf(pieces, selected.from, selected.to), typed) : null;
  const unsure = numbered ? ends.find((p) => p!.state === "check" && !typed[p!.key]) : undefined;
  return (
    // Pressing a button must not take the selection away.
    <div className="dt-bar" role="toolbar" aria-label="Selected words" style={{ left: Math.max(0, selected.left), top: selected.bottom + 8 }}
      onMouseDown={(e) => e.preventDefault()}>
      {from && to && !unsure && (
        <Button size="small" type="text" icon={<PushpinOutlined />} disabled={tooMany} title={tooMany ? "Select fewer paragraphs" : undefined}
          onClick={() => {
            onCite({ from, to, kind: cited && "start" in cited ? "para" : "page", words: { text: selected.words, at: selected.at } });
            window.getSelection()?.removeAllRanges(); // the form has the words now; the bar would cover the text
          }}>Cite in {code}…</Button>
      )}
      <Button size="small" type="text" icon={<CopyOutlined />} onClick={onWords}>Copy words</Button>
      {cited && "start" in cited && (
        <Button size="small" type="text" icon={<CopyOutlined />} title={citedWords(cited)} onClick={() => onCited(cited)}>Copy with citation</Button>
      )}
      {unsure && <Button size="small" type="text" icon={<EditOutlined />} onClick={() => onCheck(unsure)}>Check number to cite</Button>}
    </div>
  );
}
