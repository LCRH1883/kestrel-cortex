import { CheckOutlined, ClockCircleOutlined, HistoryOutlined, LinkOutlined, UndoOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, documentsUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { Alert, Button, Input } from "antd";
import { canRelink } from "./registerMenus";
import type { ReviewQueueCategory, ReviewQueueItem, ReviewQueueStatus } from "./types";

export const CHECK_STATUS: Record<ReviewQueueStatus, { label: string; tone: "warn" | "ok" | "info" | "neutral" }> = {
  open: { label: "Open", tone: "warn" },
  confirmed: { label: "Confirmed", tone: "ok" },
  relinked: { label: "Relinked", tone: "info" },
  retained_historical: { label: "Historical", tone: "neutral" },
  deferred: { label: "Deferred", tone: "neutral" },
};

export const CHECK_KINDS: Record<ReviewQueueCategory, string> = {
  allegation: "Allegation",
  response: "Response",
  draft: "Draft",
  application: "Application",
  binder: "Binder",
  task: "Task",
  undated: "Undated",
  oral_amendment: "Oral amendment",
};

/** One document check: what the court document may have changed, a note, and the decision. */
export function ReviewItemPanel({ code, item, note, onNote, busy, error, onResolve, onRelink }: {
  code: string;
  item: ReviewQueueItem;
  note: string;
  onNote: (note: string) => void;
  busy: boolean;
  error: string | null;
  onResolve: (status: ReviewQueueStatus) => void;
  onRelink: () => void;
}) {
  const status = CHECK_STATUS[item.status];
  const left = canRelink(item) ? item.left_behind : null;
  return (
    <div className="court-panel">
      <ItemHead
        meta={`${CHECK_KINDS[item.category] ?? item.category} · raised ${formatDate(item.created_at)}`}
        title={item.title}
        status={<StatusChip tone={status?.tone}>{status?.label ?? item.status}</StatusChip>}
      >
        {item.family_id && (
          <RefLink to={documentsUrl(code, item.family_id)}>{item.family_label || `Document #${item.family_id}`}</RefLink>
        )}
        {item.resolved_at && <div className="muted">Decided {formatDate(item.resolved_at)}</div>}
      </ItemHead>
      {item.detail && <PanelSection title="What changed"><p className="court-detail">{item.detail}</p></PanelSection>}
      {left && (
        <PanelSection title="Still only on the earlier paragraph">
          <ul className="court-lines">
            {left.claims.map((c) => <li key={`c${c.local_id}`}><RefLink to={claimUrl(code, c.local_id)}><span className="mono">{c.local_id}</span></RefLink></li>)}
            {left.facts.map((f) => <li key={`f${f.local_id}`} className="mono">{f.local_id}</li>)}
            {left.responses.map((r, i) => <li key={`r${i}`}>{r.title}'s response</li>)}
          </ul>
        </PanelSection>
      )}
      <PanelSection title={item.status === "open" ? "Decision" : "Change the decision"}>
        <div className="check-decide">
          <label className="reg-field">
            <span className="reg-field-label">Note (optional)</span>
            <Input placeholder="Why you decided this" value={note} disabled={busy} onChange={(e) => onNote(e.target.value)} />
          </label>
          {error && <Alert type="error" showIcon title={error} />}
          {item.status === "open" ? (
            <dl className="check-choices">
              <Choice words="Nothing needs to change.">
                <Button block type="primary" icon={<CheckOutlined aria-hidden />} loading={busy} onClick={() => onResolve("confirmed")}>Confirm</Button>
              </Choice>
              {canRelink(item) && (
                <Choice words="Move the link to the new paragraph.">
                  <Button block icon={<LinkOutlined aria-hidden />} loading={busy} onClick={onRelink}>Relink…</Button>
                </Choice>
              )}
              <Choice words="Leave it on the old wording.">
                <Button block icon={<HistoryOutlined aria-hidden />} loading={busy} onClick={() => onResolve("retained_historical")}>Keep for history</Button>
              </Choice>
              <Choice words="Decide later.">
                <Button block icon={<ClockCircleOutlined aria-hidden />} loading={busy} onClick={() => onResolve("deferred")}>Defer</Button>
              </Choice>
            </dl>
          ) : (
            <div><Button icon={<UndoOutlined aria-hidden />} loading={busy} onClick={() => onResolve("open")}>Reopen</Button></div>
          )}
        </div>
      </PanelSection>
    </div>
  );
}

function Choice({ words, children }: { words: string; children: React.ReactNode }) {
  return <><dt>{children}</dt><dd>{words}</dd></>;
}
