import { Alert, Button } from "antd";
import type { ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { claimUrl } from "@caseorg/ui/links/urls";
import type { PersonSummary, Statement } from "./summaryApi";
import { knownDate, LAST_KIND, statementWords, tiedWords } from "./summaryWords";
import "./people-page.css";

/** The counts as the list has them: still loading, failed, or there. A cell never shows 0 for the first two. */
export interface CountState {
  loading: boolean;
  people?: Record<string, PersonSummary>;
}

/** One cell of the list filled from the counts, with a grey bar while they load and a dash when they failed. Numbers stand at the end of the cell. */
export function CountCell({ state, id, draw, number }: { state: CountState; id: number; number?: boolean; draw: (s: PersonSummary) => ReactNode }) {
  const found = state.people?.[id];
  if (found) return draw(found);
  const side = number ? " pn" : "";
  return state.loading ? <span className={`pn-wait${side}`} aria-hidden /> : <span className={`muted${side}`} title="Could not be counted">—</span>;
}

export function Num({ n, title }: { n: number; title: string }) {
  return <span className={`pn num${n ? "" : " muted"}`} title={title}>{n.toLocaleString("en-CA")}</span>;
}

export function LastMentioned({ last }: { last: PersonSummary["last"] }) {
  if (!last) return <span className="muted">No date yet</span>;
  return (
    <span className="two-lines">
      <span className="num">{knownDate(last.date, formatDate)}</span>
      <span className="it-sub">{LAST_KIND[last.kind] ?? last.kind}</span>
    </span>
  );
}

/** One line above the list when the counts could not be read. The list itself stays. */
export function CountsFailed({ words, retry, busy }: { words: string; retry: () => void; busy: boolean }) {
  return (
    <Alert type="warning" showIcon className="pn-failed" title={words}
      action={<Button size="small" onClick={retry} loading={busy}>Try again</Button>} />
  );
}

/** The first claim they are tied to, how many more, and through what. */
export function SpeaksCell({ code, summary }: { code: string; summary: PersonSummary }) {
  const [first, ...more] = summary.claims;
  const why = tiedWords(summary.tied);
  if (!first && !why) return <span className="muted">Nothing linked yet</span>;
  return (
    <span className="two-lines">
      {first ? (
        <span className="one-line" title={summary.claims.map((c) => `${c.local_id} ${c.title}`).join("\n")}>
          <RefLink to={claimUrl(code, first.local_id)}><span className="id">{first.local_id}</span> {first.title}</RefLink>
          {more.length > 0 && <span className="muted num"> +{more.length}</span>}
        </span>
      ) : <span className="muted">No claim yet</span>}
      <span className="it-sub" title={why}>{why}</span>
    </span>
  );
}

export function StatementsCell({ statements }: { statements: Statement[] }) {
  const [first, ...more] = statements;
  if (!first) return <span className="pn-none"><StatusChip>No statement yet</StatusChip></span>;
  return (
    <span className="two-lines">
      <span className="one-line" title={statements.map((s) => s.label).join("\n")}>
        <RefLink to={first.url}>{first.label}</RefLink>
        {more.length > 0 && <span className="muted num"> +{more.length}</span>}
      </span>
      <span className="it-sub">{statementWords(first, formatDate)}</span>
    </span>
  );
}
