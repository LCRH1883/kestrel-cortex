import { ExclamationCircleOutlined } from "@ant-design/icons";
import { App, Button, Input } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { draftsApi, type DraftDetail, type UseDecision } from "./draftsApi";
import { useOpenTab } from "./panelSlots";
import { formatDate, formatDateTime } from "@caseorg/ui/time/zoneTime";

/**
 * Derived restriction (server/drafts/policy.py): a draft drawing on a source that is no longer
 * permitted here is read-only, its quoted passages are masked by the server, and hidden labels
 * are never sent. The user may record an express approval (append-only) unless a source is sealed.
 *
 * Above the editor this is one compact line; the full decision and the approval form live in the
 * right panel's Details tab.
 */
export function RestrictionLine({ draft }: { draft: DraftDetail }) {
  const r = draft.restriction;
  const openTab = useOpenTab();
  if (r.allowed && !r.approval) return null;
  if (r.allowed && r.approval) {
    return (
      <div className="u4-line muted" role="note">
        Used under your recorded approval of {formatDate(r.approval.at)}.{" "}
        <button type="button" className="u4-link" onClick={() => openTab("details")}>
          Details
        </button>
      </div>
    );
  }
  const names = r.blocked_sources.map((b) => b.display).join(", ");
  return (
    <div className="u4-line u4-warn" role="alert">
      <ExclamationCircleOutlined aria-hidden />
      <span className="u4-line-text" title={names}>
        Read-only: draws on a source no longer permitted here{names ? ` (${names})` : ""}. Quoted passages are withheld.
      </span>
      <button type="button" className="u4-link" onClick={() => openTab("details")}>
        {r.can_approve ? "Approve use…" : "Details"}
      </button>
    </div>
  );
}

/** Pass `code` to link each named source to its evidence details (not inside a tooltip, where links can't be reached). */
export function BlockedList({ decision, code }: { decision: UseDecision; code?: string }) {
  return (
    <ul className="u4-blocked">
      {decision.blocked_sources.map((b, i) => (
        <li key={`${b.label ?? "hidden"}-${i}`}>
          {code && b.label ? (
            <RefLink to={evidenceUrl(code, b.label)} title="Open the evidence details">
              {b.display}
            </RefLink>
          ) : (
            b.display
          )}
          {b.reason_label && <span className="muted"> — {b.reason_label}</span>}
        </li>
      ))}
    </ul>
  );
}

/** Details tab: the restriction decision, the recorded approval, and the approval form. */
export function RestrictionDetails({
  code,
  draft,
  onChanged,
}: {
  code: string;
  draft: DraftDetail;
  onChanged: () => void;
}) {
  const r = draft.restriction;
  if (r.allowed && !r.approval) {
    return <p className="muted u4-p">Every source of this {draft.format === "docx" ? "draft" : "note"} is permitted here.</p>;
  }
  if (r.allowed && r.approval) {
    return (
      <PropertyList>
        <Prop label="Approved">
          <span className="num">{formatDateTime(r.approval.at)}</span>
          {r.approval.by ? ` by ${r.approval.by}` : ""}
        </Prop>
        <Prop label="Revision">
          <span className="num">{r.approval.revision}</span>
        </Prop>
        <Prop label="Reason">“{r.approval.reason}”</Prop>
      </PropertyList>
    );
  }
  return (
    <>
      <p className="u4-p">
        <span className="dot u4-dot-bad" aria-hidden /> Not permitted here. Blocked source{r.blocked_sources.length === 1 ? "" : "s"}:
      </p>
      <BlockedList decision={r} code={code} />
      <p className="muted u4-p">
        Quoted passages are withheld. The draft is read-only and left out of search until the source is permitted again
        {r.can_approve ? " or you record an approval for this draft." : "."}
      </p>
      {r.can_approve && <ApproveForm code={code} draft={draft} onDone={onChanged} />}
    </>
  );
}

function ApproveForm({ code, draft, onDone }: { code: string; draft: DraftDetail; onDone: () => void }) {
  const { message } = App.useApp();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit() {
    setBusy(true);
    try {
      await draftsApi.approve(code, draft.id, "ui", reason.trim());
      message.success("Approval recorded");
      setReason("");
      onDone();
    } catch (e) {
      message.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="u4-form"
      aria-label="Approve this draft's use in this proceeding"
      onSubmit={(e) => {
        e.preventDefault();
        if (reason.trim()) void submit();
      }}
    >
      <label htmlFor="u4-approve-reason" className="u4-label">
        Approve this draft's use here
      </label>
      <p className="muted u4-p">
        Records a reviewed decision that this one draft may be used here although a source it quotes is not permitted on
        its own. It covers only the sources blocked now, is kept permanently, and does not apply to copies, sharing or AI
        use.
      </p>
      <Input.TextArea
        id="u4-approve-reason"
        placeholder="Why is this use permitted? (kept privately)"
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        autoSize={{ minRows: 2 }}
        maxLength={2000}
      />
      <div>
        <Button htmlType="submit" size="small" disabled={!reason.trim()} loading={busy}>
          Record approval
        </Button>
      </div>
    </form>
  );
}
