import { App, Button } from "antd";
import { fixWords, type CitationRow } from "./citationWords";
import type { CitationFixes } from "./useCitationFixes";

/** The buttons that change the draft for one citation, and why a change was not made. */
export function FixButtons({ row, fixes }: { row: CitationRow; fixes: CitationFixes }) {
  const { message } = App.useApp();
  const why = fixes.refusal(row);
  const wrongWords = row.reason === "changed_words";
  const byHand = wrongWords && !!row.source_words && (!!why || !row.fixes.includes("use_source_words"));

  async function copy() {
    try {
      await navigator.clipboard.writeText(row.source_words);
      message.success("The source’s words are copied");
    } catch {
      message.error("Could not copy. Select the words above instead.");
    }
  }

  if (!row.fixes.length && !byHand && !why && row.reason !== "quote_not_found") return null;
  return (
    <div className="cite-fixes">
      {row.fixes.map((fix) => (
        <Button key={fix} size="small" disabled={!!fixes.wait || (!!fixes.busy && fixes.busy !== row.key)} loading={fixes.busy === row.key}
          title={fixes.wait ?? undefined}
          onClick={() => (fix === "set_source" ? fixes.choose(row) : void fixes.run(row, fix))}>
          {fixWords(row, fix)}
        </Button>
      ))}
      {why && <div className="cite-item-note" role="alert">{why}</div>}
      {byHand && <button type="button" className="cite-act" onClick={() => void copy()}>Copy the source’s words</button>}
      {(wrongWords || row.reason === "quote_not_found") && (
        <div className="cite-item-note">Not a quote any more? Take off the quotation marks.</div>
      )}
    </div>
  );
}
