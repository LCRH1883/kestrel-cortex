import { PushpinOutlined, QuestionCircleOutlined } from "@caseorg/ui/icons";
import { Fragment, memo, type HTMLAttributes } from "react";
import { buttonName, pageWords, reasonWords, shownText } from "./decisionKeys";
import type { DecisionCopy, DecisionPiece } from "./types";

/** One paragraph (or a page of a copy without numbers): the number in the margin, a pin mark, and the court's words. */
export const DecisionPieceView = memo(function DecisionPieceView({ piece, copy, numbered, typed, chosen, stop, chip, pin, newPage, numberProps, onNumber, onPin }: {
  piece: DecisionPiece;
  copy: DecisionCopy;
  numbered: boolean;
  /** The number a person typed for it. */
  typed: string;
  chosen: boolean;
  /** This number is the one Tab reaches. */
  stop: boolean;
  /** Say "Check number" beside the words as well (only when there are few). */
  chip: boolean;
  pin?: number;
  newPage: boolean;
  numberProps: (key: string) => HTMLAttributes<HTMLElement>;
  onNumber: (key: string, button: HTMLElement, extend: boolean) => void;
  onPin: (id: number) => void;
}) {
  const unsure = piece.state === "check" && !typed;
  const name = buttonName(piece, typed ? { [piece.key]: typed } : {});
  return (
    <>
      {newPage && piece.page && <div className="dt-page">{pageWords(piece.page, copy, numbered)}</div>}
      <div className="dt-piece" data-key={piece.key} data-numbered={numbered || undefined} data-chosen={chosen || undefined}>
        {numbered && (
          <div className="dt-margin">
            {piece.state !== "text" && (
              <button type="button" className={`au-para${unsure ? " dt-unsure" : ""}`} data-number={piece.key} tabIndex={stop ? 0 : -1}
                aria-label={name} aria-haspopup={unsure ? undefined : "menu"} aria-current={chosen ? "true" : undefined}
                title={unsure ? `${name}. ${reasonWords(piece.reason)}` : name}
                {...numberProps(piece.key)} onClick={(e) => onNumber(piece.key, e.currentTarget, e.shiftKey)}>
                {piece.number || typed || "?"}
              </button>
            )}
            {typed && !piece.number && <span className="dt-typed">typed</span>}
            {pin && (
              <button type="button" className="dt-pin" aria-label={`Your pinpoint on ${name.toLowerCase()}`} title="Show your pinpoint" onClick={() => onPin(pin)}>
                <PushpinOutlined aria-hidden />
              </button>
            )}
          </div>
        )}
        <div className="dt-words">
          {chip && unsure && (
            <button type="button" className="dt-chip" tabIndex={-1} onClick={(e) => onNumber(piece.key, e.currentTarget, false)}>
              <QuestionCircleOutlined aria-hidden /> Check number
            </button>
          )}
          {piece.parts.map((p, i) => {
            const turned = i > 0 && p.page !== null && p.page !== piece.parts[i - 1].page;
            return (
              <Fragment key={`${p.block}-${p.start}`}>
                {turned && <span className="dt-turn">{pageWords(p.page!, copy, numbered)}</span>}
                <span data-part={i} data-lines={p.page === null || undefined} className={p.page === null ? `dt-section${p.quoted ? " dt-quoted" : ""}${p.heading ? " dt-heading" : ""}`
                  : piece.state === "text" ? "dt-lines" : undefined}>{shownText(p, piece.state === "text")}</span>{" "}
              </Fragment>
            );
          })}
        </div>
      </div>
    </>
  );
});
