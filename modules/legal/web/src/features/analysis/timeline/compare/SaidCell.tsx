import { Tooltip } from "antd";
import { useState } from "react";
import { AccountMark } from "@caseorg/core-web/features/chronology/AccountMark";
import { markWords, NOTHING_RECORDED, ONLY_HERE } from "@caseorg/core-web/features/chronology/accountMarkWords";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { sourceWhere, type EventAccount, type PersonMark } from "@caseorg/core-web/features/chronology/types";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { passageText } from "@caseorg/viewers/pdf/cite";

/** One person's accounts of an event: their words, the date they give, the page, and how it compares with lane 1. */
export function SaidCell({ code, accounts, marks, only }: {
  code: string; accounts: EventAccount[]; marks: PersonMark[]; only: boolean;
}) {
  if (!accounts.length) {
    return <Tooltip title={NOTHING_RECORDED}><span className="muted" tabIndex={0}>Nothing recorded</span></Tooltip>;
  }
  return (
    <div className="cmp-said">
      {accounts.map((a) => {
        const mark = marks.find((m) => m.right === a.id);
        const text = a.wording || (a.source && passageText(a.source)) || a.source_text;
        return (
          <div className="cmp-said-one" key={a.id}>
            {text ? <LongText text={text} /> : <span className="muted">No words recorded</span>}
            <div className="cmp-said-meta">
              <span className="num">{dateText(a.date_label)}</span>
              {a.source && (
                <span>
                  <RefLink to={`/c/${code}/read/${encodeURIComponent(a.source.label)}?v=${a.source.version}&page=${a.source.page_start ?? 1}&anchor=${a.source.anchor_id}`}>
                    <span className="id">{a.source.label}</span>
                  </RefLink>{" "}
                  {[a.source.version > 1 && `version ${a.source.version}`, sourceWhere(a.source)].filter(Boolean).join(", ")}
                </span>
              )}
            </div>
            <div className="cmp-said-marks">
              {mark && <AccountMark words={markWords(mark)} inline />}
              {only && <AccountMark words={ONLY_HERE} />}
              {a.relation === "competing" && <StatusChip tone="warn" title="Set by a person">Competing version</StatusChip>}
            </div>
          </div>
        );
      })}
    </div>
  );
}

const LONG = 160;

/** Two lines, then "Show more". */
function LongText({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const long = text.length > LONG;
  return (
    <div>
      <div className={long && !open ? "cmp-said-text cmp-said-text--short" : "cmp-said-text"}>{text}</div>
      {long && (
        <button type="button" className="cmp-more ref-link" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Show less" : "Show more"}
        </button>
      )}
    </div>
  );
}
