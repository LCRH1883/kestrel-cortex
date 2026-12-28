import { FileTextOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, correspondenceUrl, documentsUrl, readerUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { Button } from "antd";
import { useNavigate } from "react-router-dom";
import type { ProceduralEventRow } from "./types";

/** One court event: what happened, its document, letter and claim, and who was served. */
export function CourtEventPanel({ code, event }: { code: string; event: ProceduralEventRow }) {
  const navigate = useNavigate();
  return (
    <div className="court-panel">
      <ItemHead
        meta={event.event_kind_label}
        title={event.title || event.event_kind_label}
        status={<>
          <span className="num">{formatDate(event.event_date, "Undated")}</span>
          <StatusChip tone={event.certainty === "confirmed" ? "ok" : "warn"}>{event.certainty_label}</StatusChip>
        </>}
        actions={event.family_id && event.family_label ? (
          <Button type="primary" icon={<FileTextOutlined aria-hidden />} onClick={() => navigate(documentsUrl(code, event.family_id))}>
            Open the document
          </Button>
        ) : undefined}
      />
      <PanelSection title="Details">
        <PropertyList>
          <Prop label="Kind of event">{event.event_kind_label}</Prop>
          {event.actor_label && <Prop label="Acting party"><span className="chip chip--person">{event.actor_label}</span></Prop>}
          {event.family_id && event.family_label && (
            <Prop label="Document">
              <RefLink to={documentsUrl(code, event.family_id)}>{event.family_label}</RefLink>
              {event.version_number ? <div className="muted">version {event.version_number}</div> : null}
            </Prop>
          )}
          {event.evidence?.label && (
            <Prop label="Source file">
              <RefLink to={readerUrl(code, event.evidence.label, event.evidence.version, 1)}>
                <span className="mono">{event.evidence.label}</span>
              </RefLink>
            </Prop>
          )}
          {event.source_correspondence && (
            <Prop label="Letter or email">
              <RefLink to={correspondenceUrl(code, event.source_correspondence.label)}>
                <span className="mono">{event.source_correspondence.label}</span>
              </RefLink>{" "}
              {event.source_correspondence.title}
            </Prop>
          )}
          {event.claim && (
            <Prop label="Claim">
              <RefLink to={claimUrl(code, event.claim.local_id)}>
                <span className="mono">{event.claim.local_id}</span> · {event.claim.title}
              </RefLink>
            </Prop>
          )}
          {event.notes && <Prop label="Notes">{event.notes}</Prop>}
        </PropertyList>
      </PanelSection>
      {event.recipients.length > 0 && (
        <PanelSection title="Served on" count={event.recipients.length}>
          <ul className="court-lines">
            {event.recipients.map((r) => (
              <li key={r.id} className="cell2">
                <span className="cell2-main">{r.recipient_name || "Recipient"}</span>
                <span className="cell2-sub">
                  <span>{r.method_label}{r.served_on ? `, ${formatDate(r.served_on)}` : ""}</span>
                  {r.acknowledged && <span>receipt acknowledged</span>}
                </span>
                {r.notes && <span className="cell2-sub">{r.notes}</span>}
              </li>
            ))}
          </ul>
        </PanelSection>
      )}
    </div>
  );
}
