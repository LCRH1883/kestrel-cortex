import { Fragment } from "react";
import type { ParagraphMarks } from "../types";
import "./markedText.css";
import { paragraphView, type MarkedPiece, type MarksView } from "./paragraphText";

/** Runs of text drawn with their marks: removed words struck out (<del>), added words underlined (<ins>). */
export function MarkedPieces({ pieces, limit }: { pieces: MarkedPiece[]; limit?: number }) {
  let room = limit ?? Infinity;
  const shown: MarkedPiece[] = [];
  for (const piece of pieces) {
    if (room <= 0) break;
    const chars = Array.from(piece.text);
    shown.push(chars.length > room ? { ...piece, text: `${chars.slice(0, room).join("").trimEnd()}…` } : piece);
    room -= chars.length;
  }
  return (
    <>
      {shown.map((piece, i) => {
        const text = piece.underlined ? <ins className="para-added">{piece.text}</ins> : piece.text;
        return piece.struck ? <del key={i} className="para-removed">{text}</del> : <Fragment key={i}>{text}</Fragment>;
      })}
    </>
  );
}

/**
 * A paragraph's own wording as the PDF prints it in an amended pleading: removed words struck out, added
 * words underlined. <del> and <ins> say so to screen readers; the lines show it. `view` reads it as it now
 * stands or as it stood before instead. A paragraph struck out whole after it is not part of its wording
 * (see `paragraphView`). `limit` cuts long text short.
 */
export function MarkedText({ text, marks, limit, view }: {
  text: string;
  marks?: ParagraphMarks | null;
  limit?: number;
  view?: MarksView;
}) {
  const shown = paragraphView(text, marks, view);
  if (shown.empty && view && view !== "shown") {
    return <span className="para-none">{view === "before" ? "Added by the amendment." : "Struck out by the amendment."}</span>;
  }
  return <MarkedPieces pieces={shown.pieces} limit={limit} />;
}
