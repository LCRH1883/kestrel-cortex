import { ArrowLeftOutlined, DownloadOutlined, PaperClipOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Skeleton } from "antd";
import { lazy, Suspense, useState } from "react";
import { api, apiUrl } from "@caseorg/api-client/api";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { bytes } from "../evidence/kinds";
import "./inboxReadingPane.css";

const InboxPdfAttachment = lazy(() => import("./InboxPdfAttachment"));

interface InboxAttachment {
  path: string;
  filename: string;
  size: number;
  preview: "pdf" | "image" | "text" | null;
}

interface InboxMessage {
  subject: string;
  sent_at: string | null;
  participants: { role: string; display_name: string; address: string }[];
  body: string;
  has_html: boolean;
  parse_message: string;
  attachments: InboxAttachment[];
}

export function InboxReadingPane({ acquisitionId }: { acquisitionId: number }) {
  const endpoint = `correspondence/inbox-messages/${acquisitionId}`;
  const [format, setFormat] = useState<"text" | "formatted">("text");
  const [attachment, setAttachment] = useState<InboxAttachment | null>(null);
  const message = useQuery({
    queryKey: ["inbox-email-preview", acquisitionId],
    queryFn: ({ signal }) => api<InboxMessage>(endpoint, { signal }),
    gcTime: 0,
    retry: false,
  });

  if (message.isPending) return <Skeleton active className="inbox-read" />;
  if (message.isError) return <Alert type="error" showIcon title={message.error.message} />;
  const email = message.data;
  const attachmentUrl = (part: InboxAttachment) => apiUrl(`${endpoint}/parts/${encodeURIComponent(part.path)}`);
  const addressList = (...roles: string[]) => email.participants.filter((person) => roles.includes(person.role))
    .map(({ display_name, address }) => display_name && address ? `${display_name} <${address}>` : display_name || address)
    .filter(Boolean).join(", ");
  const addresses = [
    ["From", addressList("from") || addressList("sender")], ["To", addressList("to")], ["Cc", addressList("cc")],
  ];

  if (attachment) {
    const url = attachmentUrl(attachment);
    return (
      <section className="inbox-read" aria-label="Attachment preview">
        <div className="inbox-read-actions">
          <Button size="small" icon={<ArrowLeftOutlined />} onClick={() => setAttachment(null)}>Back to email</Button>
          <Button size="small" icon={<DownloadOutlined />} href={`${url}?download=1`} download>Download</Button>
        </div>
        <h2>{attachment.filename}</h2>
        {attachment.preview === "pdf" ? (
          <Suspense fallback={<Skeleton active />}><InboxPdfAttachment file={url} /></Suspense>
        ) : attachment.preview === "image" ? (
          <img src={url} alt={attachment.filename} className="inbox-read-image" />
        ) : (
          <iframe className="inbox-read-frame" src={url} sandbox="" title={attachment.filename} />
        )}
      </section>
    );
  }

  return (
    <section className="inbox-read" aria-label="Email reading pane">
      <header className="inbox-read-header">
        <h2>{email.subject || "(No subject)"}</h2>
        <dl>
          {addresses.filter(([, value]) => value).map(([label, value]) => (
            <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
          ))}
          {email.sent_at && <div><dt>Sent</dt><dd><time dateTime={email.sent_at}>{formatDateTime(email.sent_at)}</time></dd></div>}
        </dl>
      </header>
      {!!email.attachments.length && (
        <section className="inbox-read-attachments" aria-label="Attachments">
          <h3>Attachments ({email.attachments.length})</h3>
          <ul>
            {email.attachments.map((part) => (
              <li key={part.path}>
                <PaperClipOutlined aria-hidden />
                <span className="inbox-read-filename" title={part.filename}>{part.filename}</span>
                <span className="muted num">{bytes(part.size)}</span>
                {part.preview && <Button size="small" type="text" onClick={() => setAttachment(part)} aria-label={`Preview ${part.filename}`}>Preview</Button>}
                <Button size="small" type="text" icon={<DownloadOutlined />} href={`${attachmentUrl(part)}?download=1`}
                  aria-label={`Download ${part.filename}`} title={`Download ${part.filename}`} download />
              </li>
            ))}
          </ul>
        </section>
      )}
      {email.has_html && (
        <div><PickMenu label="Email format" value={format} onChange={setFormat}
          options={[{ label: "Plain text", value: "text" }, { label: "Formatted", value: "formatted" }]} /></div>
      )}
      {format === "formatted" ? (
        <iframe title="Formatted email" className="inbox-read-frame" sandbox="" referrerPolicy="no-referrer" src={apiUrl(`${endpoint}/html`)} />
      ) : (
        <div className="inbox-read-body">{email.body || email.parse_message || "No readable message body."}</div>
      )}
    </section>
  );
}
