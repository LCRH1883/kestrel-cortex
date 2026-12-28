import { Checkbox } from "antd";
import { OrderedListOutlined, UserOutlined } from "@caseorg/ui/icons";
import { AiMark } from "@caseorg/core-web/features/ai/AiMark";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { CheckChip } from "./CheckChip";
import { tickable } from "./tickedRows";
import { byStatus, MADE_WORDS, madeBy, STATUS_TONE, STATUS_WORDS, type SuggestionRow } from "./suggestionWords";

/** Every suggestion on screen: what it would add, its kind, what to check about it, and who made it. */
export function SuggestionTable({ code, rows, grouped, selected, onSelect, ticked, setTicked, allTicked }: {
  code: string;
  rows: SuggestionRow[];
  /** Under a heading per status, for Everything. */
  grouped: boolean;
  selected: string | null;
  onSelect: (key: string) => void;
  ticked: ReadonlySet<string>;
  setTicked: (keys: Set<string>) => void;
  /** The box that ticks every row that may be accepted together. */
  allTicked: { checked: boolean; some: boolean; disabled: boolean; label: string; onChange: (on: boolean) => void };
}) {
  const boxes = tickable(rows).length > 0;
  const line = (r: SuggestionRow) => (
    <tr key={r.key} data-key={r.key} className={r.key === selected ? "is-selected" : undefined}
      onClick={(e) => { if (!(e.target as HTMLElement).closest("a, button, label")) onSelect(r.key); }}>
      {boxes && (
        <td className="sgi-tick">
          {r.can_tick && (
            <Checkbox aria-label={`Select ${r.title}`} checked={ticked.has(r.key)} onChange={(e) => {
              const next = new Set(ticked);
              if (e.target.checked) next.add(r.key);
              else next.delete(r.key);
              setTicked(next);
            }} />
          )}
        </td>
      )}
      <td>
        <button type="button" className="sgi-open" aria-current={r.key === selected ? "true" : undefined} title={r.title} onClick={() => onSelect(r.key)}>
          {r.title}
        </button>
        <span className="sgi-second">{second(code, r)}</span>
        {r.summary && <span className="sgi-second sgi-cut" title={r.summary}>{r.summary}</span>}
      </td>
      <td className="sgi-kind">{r.kind_label || r.source_label}</td>
      <td className="sgi-cites"><CheckChip row={r} /></td>
      <td className="sgi-from" title={r.by || undefined}><Made row={r} /></td>
    </tr>
  );
  const groups = grouped ? byStatus(rows) : [{ status: null, rows }];
  return (
    <div className="sgi-wrap">
      <table className="sgi-table" aria-label="AI suggestions">
        <colgroup>
          {boxes && <col className="sgi-tick" />}<col /><col className="sgi-kind" /><col className="sgi-cites" /><col className="sgi-from" />
        </colgroup>
        <thead>
          <tr>
            {boxes && (
              <th className="sgi-tick">
                <Checkbox aria-label={allTicked.label} title={allTicked.label} checked={allTicked.checked} disabled={allTicked.disabled} indeterminate={allTicked.some}
                  onChange={(e) => allTicked.onChange(e.target.checked)} />
              </th>
            )}
            <th>What would be added</th><th className="sgi-kind">Kind</th><th className="sgi-cites">Checks</th><th className="sgi-from">From</th>
          </tr>
        </thead>
        {groups.map((g) => (
          <tbody key={g.status ?? "rows"}>
            {g.status && (
              <tr className="sgi-group">
                <th colSpan={boxes ? 5 : 4} scope="rowgroup">
                  <StatusChip tone={STATUS_TONE[g.status]}>{STATUS_WORDS[g.status]}</StatusChip> <span className="num">{g.rows.length}</span>
                </th>
              </tr>
            )}
            {g.rows.map(line)}
          </tbody>
        ))}
      </table>
    </div>
  );
}

/** The quiet line under the title: its reference, the documents and claim it is about, when, and why it still waits. */
function second(code: string, r: SuggestionRow) {
  const labels = (r.from ?? "").split(/,\s*/).filter(Boolean);
  return (
    <>
      {r.ref && <><span className="id">{r.ref}</span> · </>}
      {labels.map((l) => <span key={l}><RefLink to={evidenceUrl(code, l)}>{l}</RefLink> · </span>)}
      {r.for && <>for <RefLink to={`/c/${encodeURIComponent(code)}/claims/${encodeURIComponent(r.for)}`}>{r.for}</RefLink> · </>}
      {formatDate(r.created_at)}
      {r.status_note && <> · {r.status_note}</>}
      <span className="sgi-narrow"> · {r.kind_label || r.source_label} · {MADE_WORDS[madeBy(r)]}</span>
    </>
  );
}

export function Made({ row }: { row: SuggestionRow }) {
  const made = madeBy(row);
  if (made === "ai") return <AiMark plain>{MADE_WORDS.ai}</AiMark>;
  return <span className="sgi-made">{made === "rule" ? <OrderedListOutlined aria-hidden /> : <UserOutlined aria-hidden />} {MADE_WORDS[made]}</span>;
}
