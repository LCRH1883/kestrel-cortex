import { RecordLinks } from "../links/RecordLinks";
import { DownloadOutlined, ExportOutlined, RollbackOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Popconfirm, Skeleton, Space } from "antd";
import { lazy, Suspense } from "react";
import { useNavigate } from "react-router-dom";
import { api, apiUrl, type EvidenceDetail } from "@caseorg/api-client/api";
import { readerUrl } from "@caseorg/ui/links/urls";
import { useRemoveFromCase } from "./MoveToCase";
import { SendToButton, useSendTo } from "./sendTo";

const PdfPreview = lazy(() => import("../inbox/InboxPdfAttachment"));
const enc = encodeURIComponent;

/**
 * A letter (or other document) filed in Correspondence: its file, and what can be done with it. It stays
 * correspondence; Send to → Evidence makes a separate evidence copy, Court documents a separate CD copy.
 */
export function LetterDetail({ code, label }: { code: string; label: string }) {
  const navigate = useNavigate();
  const send = useSendTo(code);
  const remove = useRemoveFromCase();
  const item = useQuery({
    queryKey: ["correspondence", code, "letter", label],
    queryFn: () => api<EvidenceDetail>(`proceedings/${enc(code)}/evidence/${enc(label)}`),
  });
  if (item.isPending) return <Skeleton active style={{ padding: 16 }} />;
  if (item.isError) return <Alert type="error" showIcon title={item.error.message} style={{ margin: 16 }} />;
  const d = item.data;
  const latest = d.versions[d.versions.length - 1];
  const file = latest ? apiUrl(`proceedings/${enc(code)}/evidence/${enc(label)}/versions/${latest.number}/file`) : "";

  return (
    <div style={{ padding: "12px 16px", display: "flex", flexDirection: "column", gap: 12 }}>
      <div>
        <div className="muted" style={{ fontSize: 12 }}>
          <span className="mono">{d.label}</span> · Letter
          {latest ? ` · ${latest.original_name}` : ""}
        </div>
        <h2 style={{ margin: "2px 0 0", fontSize: 16, fontWeight: 600 }}>{d.title}</h2>
      </div>
      <Space wrap size={8}>
        <RecordLinks code={code} source={`file:${label}`} />
        <Button size="small" icon={<ExportOutlined />} onClick={() => navigate(readerUrl(code, label, latest?.number))}>
          Open
        </Button>
        {file && (
          <Button size="small" icon={<DownloadOutlined />} href={`${file}?download=1`}>
            Download
          </Button>
        )}
        <SendToButton
          items={send.items({ label, version: latest?.number, title: d.title, emailLabel: label, isEmail: false })}
        />
        <Popconfirm
          title={`Remove ${label} from ${code}?`}
          description="It goes back to the Correspondence inbox (Unsorted) unless another case has it."
          okText="Remove"
          onConfirm={() =>
            remove.mutateAsync({ code, label }).then(() => navigate(`/c/${code}/correspondence`))
          }
        >
          <Button size="small" icon={<RollbackOutlined />} loading={remove.isPending}>
            Remove from case
          </Button>
        </Popconfirm>
      </Space>
      {d.evidence_copies && d.evidence_copies.length > 0 && (
        <div className="muted" style={{ fontSize: 12 }}>
          Evidence copies: {d.evidence_copies.join(", ")}
        </div>
      )}
      {send.node}
      {latest?.kind === "pdf" ? (
        <Suspense fallback={<Skeleton active />}>
          <PdfPreview file={file} />
        </Suspense>
      ) : (
        <p className="muted" style={{ margin: 0 }}>
          Use Open to read it, or Download for the original file.
        </p>
      )}
    </div>
  );
}
