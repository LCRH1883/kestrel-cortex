import { FileSearchOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { useSourceParams } from "@caseorg/viewers/SourcePane";
import { passageText } from "@caseorg/viewers/pdf/cite";
import { ROLE_LABEL } from "./suggestionText";
import type { SuggestionCitation } from "./types";

/** The words a suggestion rests on, each with where it is; one that was not found says why. */
export function CitedPassages({ citations, onOpenSource }: { citations: SuggestionCitation[]; onOpenSource: () => void }) {
  if (!citations.length) return <p className="sg-quiet">No passages cited.</p>;
  return (
    <ol className="sg-citations">
      {citations.map((c) => <Passage key={c.id} c={c} onOpenSource={onOpenSource} />)}
    </ol>
  );
}

function Passage({ c, onOpenSource }: { c: SuggestionCitation; onOpenSource: () => void }) {
  const src = useSourceParams();
  const pages = c.place ? c.place
    : c.page_start == null ? "" : c.page_end && c.page_end !== c.page_start ? `pages ${c.page_start}–${c.page_end}` : `page ${c.page_start}`;
  const name = [c.item_label, c.version ? `v${c.version}` : "", pages].filter(Boolean).join(" ");
  const isOpen = !!c.anchor_id && src.anchor === c.anchor_id;
  if (!c.resolved)
    return (
      <li className="sg-cite sg-cite-bad">
        <StatusChip tone="warn">Not found</StatusChip>
        <p>Said to be in <code className="sg-ref">{c.reference}</code> ({ROLE_LABEL[c.role].toLowerCase()})</p>
        <p className="sg-quiet">{c.problem || "This reference is not available to this proceeding."}</p>
      </li>
    );
  return (
    <li className="sg-cite">
      {c.quote && <blockquote className="sg-quote">{passageText(c)}</blockquote>}
      <div className="sg-cite-head">
        {c.reader_href ? <RefLink to={c.reader_href}>{name}</RefLink> : <span>{name || <code className="sg-ref">{c.reference}</code>}</span>}
        <span className="sg-quiet">{ROLE_LABEL[c.role]}</span>
        {c.item_label && c.version && (
          <Button
            type="link"
            className="sg-open"
            icon={<FileSearchOutlined aria-hidden />}
            aria-pressed={isOpen}
            onClick={() => {
              src.open({ label: c.item_label!, v: c.version!, page: c.page_start ?? 1, anchor: c.anchor_id ?? undefined });
              onOpenSource();
            }}
          >
            {isOpen ? "Passage open" : "Open passage"}
          </Button>
        )}
      </div>
    </li>
  );
}
