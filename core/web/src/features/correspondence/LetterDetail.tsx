import { DownloadOutlined, ExportOutlined, RollbackOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Skeleton } from "antd";
import { Fragment, lazy, Suspense } from "react";
import { useNavigate } from "react-router-dom";
import { api, apiUrl, type EvidenceDetail } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, evidenceUrl, readerUrl } from "@caseorg/ui/links/urls";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { BackToList } from "./BackToList";
import { useRemoveFromCase } from "./MoveToCase";
import { SendToButton, useSendTo } from "./sendTo";
import { saveFile } from "../downloads/saveFile";

const PdfPreview = lazy(() => import("../inbox/InboxPdfAttachment"));
const enc = encodeURIComponent;

/**
 * A letter (or other document) filed in Correspondence: its file, and what can be done with it. It stays
 * correspondence; Send to → Evidence makes a separate evidence copy, Court documents a separate CD copy.
 */
export function LetterDetail({ code, label }: { code: string; label: string }) {
  const navigate = useNavigate();
  const { modal } = AntApp.useApp();
  const send = useSendTo(code);
  const remove = useRemoveFromCase();
  const item = useQuery({
    queryKey: ["correspondence", code, "letter", label],
    queryFn: () => api<EvidenceDetail>(`proceedings/${enc(code)}/evidence/${enc(label)}`),
  });
  const lead = <><BackToList code={code} /><RefLink to={correspondenceUrl(code, label)}>{label}</RefLink></>;
  if (item.isPending) return <><PageHeader lead={lead} title="Letter" /><Skeleton active className="corr-pad" /></>;
  if (item.isError) return <><PageHeader lead={lead} title="Letter" /><Alert className="corr-notice" type="error" showIcon title={item.error.message} /></>;
  const d = item.data;
  const latest = d.versions[d.versions.length - 1];
  const file = latest ? apiUrl(`proceedings/${enc(code)}/evidence/${enc(label)}/versions/${latest.number}/file`) : "";
  const read = () => navigate(readerUrl(code, label, latest?.number));

  return (
    <>
      <PageHeader lead={lead} title={d.title} sub={latest ? `Letter · ${latest.original_name}` : "Letter"}
        actions={
          <>
            <SendToButton items={send.items({ label, version: latest?.number, title: d.title, emailLabel: label, isEmail: false })} />
            <MoreMenu label={`More actions for ${label}`} items={[
              { key: "open", label: "Open in the reader", icon: <ExportOutlined />, onSelect: read },
              ...(file ? [{ key: "download", label: "Download the original", icon: <DownloadOutlined />,
                onSelect: () => saveFile(`${file}?download=1`) }] : []),
              { type: "divider" },
              {
                key: "remove", label: "Remove from case…", icon: <RollbackOutlined />,
                onSelect: () => modal.confirm({
                  title: `Remove ${label} from ${code}?`,
                  content: "It goes back to Inbox → Mail (To file) unless another case has it.",
                  okText: "Remove",
                  onOk: () => remove.mutateAsync({ code, label }).then(() => navigate(`/c/${code}/correspondence`)),
                }),
              },
            ]} />
          </>
        } />
      <div className="corr-scroll corr-pad corr-letter-file">
        {!!d.evidence_copies?.length && (
          <p className="corr-note">
            Evidence copies: {d.evidence_copies.map((ev, i) => <Fragment key={ev}>{i > 0 && ", "}<RefLink to={evidenceUrl(code, ev)}>{ev}</RefLink></Fragment>)}
          </p>
        )}
        {send.node}
        {latest?.kind === "pdf" ? (
          <Suspense fallback={<Skeleton active />}><PdfPreview file={file} /></Suspense>
        ) : (
          <>
            <p className="muted">This kind of file has no preview here.</p>
            <p><Button icon={<ExportOutlined />} onClick={read}>Open</Button></p>
          </>
        )}
      </div>
    </>
  );
}
