import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { Button } from "antd";
import type { RegisterParagraphRow } from "../types";
import { answerChip } from "./answers";
import { MarkedText } from "./MarkedText";
import { allegationWords, pageText, printedDiffers, type MarksView } from "./paragraphText";

/** The chosen paragraph: what each party answered, where it is in the file, and its allegations. */
export function ParagraphPanel({ code, p, view, onPage, onAnswer, onLink }: {
  code: string;
  p: RegisterParagraphRow;
  view: MarksView;
  onPage: (page: number) => void;
  onAnswer: () => void;
  onLink: () => void;
}) {
  const page = p.page ? (
    <Button type="link" size="small" className="para-page" aria-label={`Show PDF page ${p.page}`} onClick={() => onPage(p.page!)}>
      {pageText(p).replace(/^p/, "P")} of the PDF
    </Button>
  ) : undefined;
  if (p.kind === "heading") {
    return <div className="court-panel"><ItemHead meta="Heading" title={p.text || "Heading"}>{page}</ItemHead></div>;
  }
  const usable = !!allegationWords(p);
  return (
    <div className="court-panel">
      <ItemHead title={`Paragraph ${p.label}`} meta={p.part || undefined}
        status={p.responses.length ? [...new Map(p.responses.map((r) => [answerChip(r).key, answerChip(r)])).values()].map((a) => (
          <StatusChip key={a.key} tone={a.tone}>{a.label}</StatusChip>
        )) : <StatusChip>{p.left_out ? "Left out" : usable ? "No answer" : "No current wording"}</StatusChip>}>
        {page}
      </ItemHead>
      <PanelSection title="Wording">
        <p className="para-serif">{(view !== "before" && p.corrected_text)
          || <MarkedText text={p.text} marks={p.marks} view={view} />}</p>
        {p.corrected_text && (
          <details><summary>As printed</summary><p className="para-serif"><MarkedText text={p.text} marks={p.marks} /></p></details>
        )}
      </PanelSection>
      <PanelSection title="Answers" count={p.responses.length} extra={usable && <Button size="small" type="text" onClick={onAnswer}>Record</Button>}>
        {!p.responses.length && (
          <p className="muted">
            {usable ? "No answer is recorded for this paragraph." : "No answer is expected for this paragraph."}
          </p>
        )}
        {p.responses.map((r) => (
          <div key={r.id} className="para-answer">
            <strong>{r.responding_party}</strong>
            {r.summary && <p className="para-serif">{r.summary}</p>}
            <PropertyList>
              <Prop label="Position">{r.stance_label}</Prop>
              {r.qualification_text && <Prop label="Qualification">{r.qualification_text}</Prop>}
              {r.responding_locator && <Prop label="Answered at">{r.responding_locator}</Prop>}
              <Prop label="Basis">{r.basis_kind_label}</Prop>
              {r.rule_reference && <Prop label="Rule">{r.rule_reference}</Prop>}
            </PropertyList>
          </div>
        ))}
      </PanelSection>
      <PanelSection title="Linked claims" count={p.claims.length} extra={usable && <Button size="small" type="text" onClick={onLink}>Link</Button>}>
        {!p.claims.length && <p className="muted">No claim is linked to this paragraph.</p>}
        <ul className="court-lines">
          {p.claims.map((c) => (
            <li key={c.id} className="cell2">
              <RefLink to={claimUrl(code, c.local_id)}><span className="mono">{c.local_id}</span> {c.title}</RefLink>
              <span className="cell2-sub"><span>{c.role_label}</span>{c.note && <span>{c.note}</span>}</span>
            </li>
          ))}
        </ul>
      </PanelSection>
      {(printedDiffers(p) || p.label_pinned || p.page_manual || (p.page && !p.page_verified)) && (
        <PanelSection title="This paragraph">
          <PropertyList>
            {printedDiffers(p) && <Prop label="Printed number">¶ {p.source_label}</Prop>}
            {p.label_pinned && <Prop label="Number">Typed by hand: kept when renumbering</Prop>}
            {p.page_manual ? <Prop label="Page">Set by hand</Prop>
              : p.page && !p.page_verified && <Prop label="Page">Unchecked: the text was not found in the PDF text</Prop>}
          </PropertyList>
        </PanelSection>
      )}
    </div>
  );
}
