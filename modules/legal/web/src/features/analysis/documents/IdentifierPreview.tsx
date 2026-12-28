import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Select, Space, Spin } from "antd";
import { useState } from "react";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { mentionsApi } from "./mentionsApi";
import { personUrl, type MentionJobSource } from "./mentionsModel";

const reasons = {
  too_long: "This block is too long to scan.",
  not_nfc: "This block uses unnormalized characters and cannot be scanned reliably.",
  too_many: "This block has too many matches to display safely.",
  no_locator: "This block has no fixed source reference and cannot be scanned reliably.",
};
const labels = {
  email: "Email address", phone: "Phone or fax", invoice: "Invoice reference", address: "Address", amount: "Amount",
};
const headers = {
  from: "Reported sender (From)", sender: "Reported sender (Sender)", to: "Reported recipient (To)",
  cc: "Reported recipient (Cc)", bcc: "Reported recipient (Bcc)",
};

export function IdentifierPreview({ code, jobId, sources }: { code: string; jobId: string; sources: MentionJobSource[] }) {
  const completed = sources.filter((source) => source.state === "completed");
  const [sourceId, setSourceId] = useState<number>();
  const [history, setHistory] = useState([0]);
  const source = completed.find((item) => item.id === sourceId);
  const after = history[history.length - 1];
  const query = useQuery({
    queryKey: ["mentionIdentifiers", code, jobId, sourceId, after],
    queryFn: () => {
      if (!source) throw new Error("Choose a completed document.");
      return mentionsApi.identifiers(code, jobId, source.id, after);
    },
    enabled: !!source,
    retry: false,
  });
  const data = query.isSuccess && source ? query.data : undefined;

  return (
    <Space vertical size={10} style={{ width: "100%" }}>
      <Alert type="info" title="Unverified candidates"
        description="Only common email addresses and labelled phone, fax, invoice reference, address, and amount lines are found. These are not verified and are not saved as case records. Amounts are shown as written; currency and meaning are not inferred." />
      <Select
        aria-label="Identifier source"
        placeholder="Choose a completed document"
        value={source?.id}
        style={{ minWidth: 240 }}
        options={completed.map((item) => ({ value: item.id, label: `${item.label} · v${item.version}` }))}
        onChange={(value: number) => { setSourceId(value); setHistory([0]); }}
      />
      {source?.stale && <Alert type="warning"
        title="A newer reading exists. This preview uses the scan's earlier reading; opening the source may show the newer reading." />}
      {query.isFetching && <Spin />}
      {query.isError && <Alert type="error" title={query.error.message}
        action={<Button size="small" onClick={() => void query.refetch()}>Retry</Button>} />}
      {data && (
        <>
          {data.participants && source && (
            <section aria-label="Email participants">
              <strong>Email participants</strong>
              <div>Matched from the stored email headers to verified case email addresses. This does not authenticate
                the message. Names in the document remain mentions.</div>
              <RefLink to={readerUrl(code, source.label, source.version)}>Open source email</RefLink>
              {data.participants.limited && <Alert type="warning" title="Only the first 200 participant entries were checked." />}
              {data.participants.matches.length ? (
                <ul>
                  {data.participants.matches.map(({ header, address, person }) => (
                    <li key={`${header}:${address}`}>
                      {headers[header]}: <RefLink to={personUrl(code, person.id)}>{person.name}</RefLink> · <bdi>{address}</bdi>
                    </li>
                  ))}
                </ul>
              ) : <div>No unique verified case email matches in the available headers.</div>}
            </section>
          )}
          {data.block && source && (
            <div>
              <span>{data.block.label} · {data.block.page != null ? `Page ${data.block.page}` :
                data.block.block_key ? `Section ${data.block.block_key}` : `Block ${data.block.order}`}</span>
              {" · "}
              <RefLink to={readerUrl(code, source.label, source.version, data.block.page)}>
                {data.block.page != null ? "Open page" : "Open document"}
              </RefLink>
            </div>
          )}
          {data.refused && <Alert type="warning" title={reasons[data.refused]} />}
          {!data.refused && !data.candidates.length && <EmptyState title="No candidates in this block" />}
          {data.candidates.map((candidate) => (
            <div className="di-snippet" key={`${candidate.kind}:${candidate.start}:${candidate.end}`}>
              <strong>{labels[candidate.kind]}</strong>
              <div>{candidate.snippet.before}<mark>{candidate.snippet.text}</mark>{candidate.snippet.after}</div>
            </div>
          ))}
          <Space>
            <Button size="small" disabled={history.length === 1} onClick={() => setHistory((h) => h.slice(0, -1))}>
              Previous block
            </Button>
            <Button size="small" disabled={data.next == null}
              onClick={() => { const next = data.next; if (next != null) setHistory((h) => [...h, next]); }}>
              Next block
            </Button>
          </Space>
        </>
      )}
    </Space>
  );
}
