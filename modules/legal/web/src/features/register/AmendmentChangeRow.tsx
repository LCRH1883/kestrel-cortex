import {
  CheckOutlined,
  EditOutlined,
  MergeCellsOutlined,
  MinusOutlined,
  NumberOutlined,
  PlusOutlined,
  QuestionCircleOutlined,
  ScissorOutlined,
} from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { propositionUrl } from "@caseorg/ui/links/urls";
import { Button, Input, Select } from "antd";
import type { HTMLAttributes, ReactNode } from "react";
import { AmendmentLinkChoice, StillThere } from "./AmendmentLinkChoice";
import { needsLook, type EditableMapping } from "./amendmentRows";
import { KIND_WORDS, kindWord, whatHappens, whereText } from "./amendmentSummary";
import { MarkedText } from "./paragraphs/MarkedText";
import type { ParagraphMappingKind } from "./types";

const KIND_ICON: Record<ParagraphMappingKind, ReactNode> = {
  unchanged: <CheckOutlined />,
  renumbered: <NumberOutlined />,
  changed: <EditOutlined />,
  added: <PlusOutlined />,
  removed: <MinusOutlined />,
  split: <ScissorOutlined />,
  merged: <MergeCellsOutlined />,
  uncertain: <QuestionCircleOutlined />,
};

export const KIND_OPTIONS = (Object.keys(KIND_WORDS) as ParagraphMappingKind[]).map((value) => ({ value, label: KIND_WORDS[value] }));

const SHORT = 400;

/** The wording, once: the amended paragraph with its strike-outs and underlines, or "Was / Now" when the PDF has none. */
function Wording({ row, full }: { row: EditableMapping; full: boolean }) {
  const oldP = row.old_paragraph;
  const newP = row.new_paragraph;
  const limit = full ? undefined : SHORT;
  if (!newP) {
    if (!oldP) return null;
    const text = <MarkedText text={oldP.text} marks={null} limit={limit} />;
    return <div className="reg-chg-text">{row.struck_in_pdf ? <del className="para-removed">{text}</del> : text}</div>;
  }
  const marked = Boolean(newP.marks?.struck.length || newP.marks?.underlined.length);
  const now = <MarkedText text={newP.text} marks={newP.marks} limit={limit} />;
  if (!oldP || marked || oldP.text === newP.text) return <div className="reg-chg-text">{now}</div>;
  return (
    <>
      <div className="reg-chg-text reg-chg-was">
        <span className="reg-chg-tag">Was</span>{" "}
        <MarkedText text={oldP.text} marks={oldP.marks} limit={limit} />
      </div>
      <div className="reg-chg-text">
        <span className="reg-chg-tag">Now</span>{" "}
        {now}
      </div>
    </>
  );
}

interface Props {
  code: string;
  row: EditableMapping;
  /** Links of the earlier paragraph that no row moves. */
  left: string[];
  clash: boolean;
  /** Claims some paragraph of the new version pleads once the rows are applied. */
  pleaded: ReadonlySet<number>;
  /** Its choices are showing. */
  open: boolean;
  /** Show the Part too: the numbering restarts in this pleading. */
  showPart: boolean;
  onToggle: () => void;
  onChange: (next: EditableMapping) => void;
  onKind: (kind: ParagraphMappingKind) => void;
  menu: HTMLAttributes<HTMLDivElement>;
}

/** One change in the comparison: what it is, the wording once, and one sentence on what applying it does. */
export function AmendmentChangeRow({ code, row, left, clash, pleaded, open, showPart, onToggle, onChange, onKind, menu }: Props) {
  const p = row.new_paragraph ?? row.old_paragraph;
  const part = showPart && p?.part ? p.part.split(":")[0] : "";
  const impact = row.old_paragraph?.impact ?? [];
  return (
    <div className={`reg-chg${needsLook(row) ? " is-ask" : ""}`} {...menu}>
      <div className="reg-chg-what">
        <div className="reg-chg-kind">
          {KIND_ICON[row.kind]}
          <span>{kindWord(row)}</span>
        </div>
        <div className="reg-chg-where">{[part, whereText(row)].filter(Boolean).join(" · ")}</div>
      </div>
      <div className="reg-chg-body">
        <Wording row={row} full={open} />
        <div className="reg-chg-does">
          <span>{whatHappens(row, pleaded)}</span>
          {row.kind !== "added" && (
            <Button type="link" size="small" aria-expanded={open} onClick={onToggle}>
              {open ? "Close" : "Change…"}
            </Button>
          )}
        </div>
        {impact.length > 0 && (
          <div className="muted">
            Evidence already linked stays with the earlier wording:{" "}
            {impact.map(({ fact, uses, frozen_editions }, i) => (
              <span key={fact}>
                {i > 0 && "; "}
                <RefLink to={propositionUrl(code, fact)}>{fact}</RefLink> ({uses} {uses === 1 ? "use" : "uses"}
                {frozen_editions > 0 && `, ${frozen_editions} frozen ${frozen_editions === 1 ? "edition" : "editions"}`})
              </span>
            ))}
          </div>
        )}
        {(open || needsLook(row) || row.similar_checked) && <StillThere row={row} onChange={onChange} />}
        {open && (
          <div className="reg-chg-opts">
            <label className="reg-chg-is">
              <span>This paragraph is</span>
              <Select
                aria-label="Kind of change"
                size="small"
                style={{ minWidth: 150 }}
                value={row.kind}
                onChange={(v) => onKind(v as ParagraphMappingKind)}
                options={KIND_OPTIONS}
              />
            </label>
            <AmendmentLinkChoice row={row} left={left} clash={clash} onChange={onChange} />
            <Input
              size="small"
              aria-label="Note"
              value={row.summary}
              onChange={(e) => onChange({ ...row, summary: e.target.value })}
              placeholder="Note (optional)"
            />
          </div>
        )}
      </div>
    </div>
  );
}
