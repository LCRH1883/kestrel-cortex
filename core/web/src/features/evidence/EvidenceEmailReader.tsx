import { DownloadOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Skeleton } from "antd";
import type { ReactNode } from "react";
import { api, fileUrl } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, evidenceEmailUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { EvidenceEmailAttachments } from "./EvidenceEmailAttachments";
import {
  previewWarning, sender, sentText, subject, type EmailDetail, type EmailPerson, type EvidenceEmail,
} from "./evidenceEmail";
import { FlagBadges } from "./FlagBadges";

/** "Northgate approvals approvals@example.invalid": the name first, the address quiet beside it. */
function People({ people, none }: { people: EmailPerson[]; none: string }) {
  if (!people.length) return none;
  return <ul className="ev-mail-people">{people.map((p, i) => <li key={i}>
    {p.display_name || p.address}
    {p.display_name && p.address && p.display_name !== p.address && <> <span className="muted">{p.address}</span></>}
  </li>)}</ul>;
}

/** The Message view of the details panel: one evidence email as it was sent, its attachments and its conversation. */
export function EvidenceEmailReader({ code, row, endpoint, conversation, rating }: {
  code: string;
  row: EvidenceEmail;
  endpoint: string;
  conversation: EvidenceEmail[];
  /** "Important", as set on the item. */
  rating?: ReactNode;
}) {
  const detail = useQuery({
    queryKey: ["evidence", code, "email-inbox", row.label, row.version],
    queryFn: ({ signal }) => api<EmailDetail>(`${endpoint}/${encodeURIComponent(row.label)}`, { signal }),
  });
  if (detail.isPending) return <Skeleton active className="ev-mail-pad" />;
  if (detail.isError) return <Alert type="error" showIcon title="Could not read this email" description={detail.error.message} />;
  const email = detail.data;
  const warning = previewWarning(email.parse_status);
  const original = <Button size="small" icon={<DownloadOutlined />}
    href={fileUrl(code, email.label, email.version) + "&download=1"} download>Original</Button>;
  return <article className="ev-mail-reader" aria-label="Email evidence">
    <ItemHead tag="EML" title={subject(email)}
      label={<RefLink to={evidenceUrl(code, email.label)} title="Open in Evidence files"><span className="mono">{email.label}</span></RefLink>}
      meta={email.source_label && <RefLink to={correspondenceUrl(code, email.source_label)}>From correspondence {email.source_label}</RefLink>}
      status={(!!row.flags.length || rating) && <><FlagBadges flags={row.flags} />{rating}</>} />
    <div className="ev-mail-props">
      <PropertyList labelWidth={52}>
        <Prop label="From"><People people={email.from} none="Unknown sender" /></Prop>
        <Prop label="To"><People people={email.to} none="—" /></Prop>
        {!!email.cc.length && <Prop label="Cc"><People people={email.cc} none="—" /></Prop>}
        <Prop label="Sent"><span className="num">{sentText(email)}</span> <span className="muted">as the sender wrote it</span></Prop>
      </PropertyList>
    </div>
    {warning && <Alert type="warning" showIcon className="ev-mail-warning" title={warning} action={original} />}
    {email.body_text.trim() ? <div className="ev-mail-body">{email.body_text}</div>
      : !warning && <p className="muted ev-mail-none">No readable message text. {original}</p>}
    <EvidenceEmailAttachments code={code} label={email.label} version={email.version} attachments={email.attachments} />
    {conversation.length > 1 && <PanelSection title="Conversation" count={conversation.length} defaultOpen={false}>
      <ol className="ev-mail-thread">{conversation.map(message => <li key={message.label}>
        {message.label === email.label ? <strong className="mono" aria-current="true">{message.label}</strong> :
          <RefLink className="mono" to={evidenceEmailUrl(code, message.label)}>{message.label}</RefLink>}
        {" "}{sender(message)} <span className="muted num">{sentText(message)}</span>
        <div>{subject(message)}</div>
      </li>)}</ol>
    </PanelSection>}
  </article>;
}
