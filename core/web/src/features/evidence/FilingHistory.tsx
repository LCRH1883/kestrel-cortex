import { useState } from "react";
import { formatDate, formatDateTime } from "@caseorg/ui/time/zoneTime";
import { AttachmentRepair } from "./AttachmentRepair";
import type { EvidenceDetail } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { evidenceUrl, readerUrl } from "@caseorg/ui/links/urls";

function RecordedTime({ value }: { value: string }) {
  return <time dateTime={value}>{formatDateTime(value)}</time>;
}

function placementLabel(area: string | null | undefined) {
  if (area === "") return "Evidence";
  if (area === "correspondence") return "Correspondence";
  if (area === "court_documents") return "Court documents";
  return area ? area.replaceAll("_", " ") : "Unknown";
}

/** When the item first arrived, from its receipts. */
function addedAt(item: EvidenceDetail): string | undefined {
  return item.acquisitions.map((receipt) => receipt.created_at).filter((at) => !!at).sort()[0] ?? undefined;
}

/** One line: where it is now and when it was added. "Full history" opens everything recorded. */
export function FilingHistory({ code, item }: { code: string; item: EvidenceDetail }) {
  const record = item.filing_record;
  const [openedReceipts, setOpenedReceipts] = useState<Record<number, boolean>>({});
  const added = addedAt(item);
  const canRepair = item.versions.some(version => version.kind === "email");
  return (
    <PanelSection title="Filing history">
      <div className="ev-history">
      <div>{record?.placement == null ? "Placement not recorded" : `In ${placementLabel(record.placement)} now`}</div>
      {added && <div className="ev-place-detail">Added <time dateTime={added}>{formatDate(added, added)}</time></div>}
      <details className="ev-history-full">
      <summary>Full history</summary>
      <div>Current placement in {code} · {placementLabel(record?.placement)}</div>
      <details>
        <summary>Item history</summary>
        {record?.events.map(event => (
          <div key={event.id}>
            <RecordedTime value={event.at} /> · {event.action === "evidence.moved" ? "Move recorded" : "Placement recorded"}
            {event.actor_label && ` · ${event.actor_label}`} · Audit record {event.id}
          </div>
        ))}
        {record?.reviews?.map(review => (
          <div key={review.id}>
            <RecordedTime value={review.at} /> · Review recorded
            {review.relevance && ` · ${review.relevance}`}{review.actor_label && ` · ${review.actor_label}`}
            {" · "}Review decision {review.id}
          </div>
        ))}
        {item.copied_from && (
          <div>
            Recorded copy of{" "}
            <RefLink to={evidenceUrl(code, item.copied_from.label)}>
              {item.copied_from.label}{item.copied_from.version && ` v${item.copied_from.version}`}
            </RefLink>
          </div>
        )}
        {item.attachment_origins?.map(source => (
          <div key={JSON.stringify(source)}>
            Recorded attachment association for v{source.child_version} · part {source.locator ?? source.occurrence} of{" "}
            <RefLink to={readerUrl(code, source.parent, source.version, null)}>
              {source.parent} v{source.version}
            </RefLink>
          </div>
        ))}
        <div>Earlier filing activity unknown.</div>
      </details>
      {item.acquisitions.map(receipt => (
        <details key={receipt.id} onToggle={event => {
          const open = event.currentTarget.open;
          setOpenedReceipts(previous => ({ ...previous, [receipt.id]: open }));
        }}>
          <summary>Receipt {receipt.id} · {receipt.original_filename}</summary>
          {receipt.received_on && <div>Receipt date supplied · <time dateTime={receipt.received_on}>{formatDate(receipt.received_on, receipt.received_on)}</time></div>}
          {receipt.created_at && (
            <div>Import recorded · <RecordedTime value={receipt.created_at} />{receipt.recorded_by && ` · ${receipt.recorded_by}`}</div>
          )}
          {receipt.grants.flatMap(grant => (grant.history ?? []).map(entry => (
            <div key={entry.id}>
              <RecordedTime value={entry.changed_at} /> · {grant.purpose} · {grant.audience} ·{" "}
              {entry.from_status && `${entry.from_status} → `}{entry.to_status}
              {entry.changed_by && ` · ${entry.changed_by}`} · Grant change {entry.id}
            </div>
          )))}
          {canRepair && openedReceipts[receipt.id] && (
            <AttachmentRepair code={code} label={item.label} receipt={receipt.id} />
          )}
          {!receipt.grants.some(grant => grant.history?.some(entry => !entry.from_status)) && (
            <div>Earlier filing activity unknown.</div>
          )}
        </details>
      ))}
      </details>
      </div>
    </PanelSection>
  );
}
