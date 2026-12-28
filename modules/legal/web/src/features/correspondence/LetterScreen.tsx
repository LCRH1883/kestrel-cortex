import { CheckCircleOutlined, ArrowRightOutlined, DeleteOutlined, DownloadOutlined, EditOutlined, LinkOutlined, MailOutlined, PlusOutlined,
  SendOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Skeleton } from "antd";
import { Fragment, lazy, Suspense, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { BackToList } from "@caseorg/core-web/features/correspondence/BackToList";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, readerUrl } from "@caseorg/ui/links/urls";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { Workspace, type SidePanel } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import {
  correspondenceDownloadUrl, correspondenceFileUrl, deleteCaseCorrespondence, getCaseCorrespondence, updateCaseCorrespondence,
  type CaseCorrespondenceEntry, type CorrespondenceVersion, type RecipientDirectory,
} from "./api";
import { LetterDetailsTab } from "./LetterDetailsTab";
import { LetterRequests } from "./LetterRequests";
import { LetterActivityTab, LetterVersionsTab } from "./LetterVersionsTab";
import { LinkRecordModal, type RecordKind } from "./LinkRecordModal";
import { NewVersionModal } from "./NewVersionModal";
import { useLetterRequests } from "./requestsApi";
import { saveFile } from "@caseorg/core-web/features/downloads/saveFile";
import "./letters.css";

const PdfPreview = lazy(() => import("@caseorg/core-web/features/inbox/InboxPdfAttachment"));

/**
 * A letter written here (or an email being tracked): its stages, what it asks for and its text in the centre;
 * Details · Versions · Activity on the right; the rest of the case's correspondence on the left.
 */
export function LetterScreen({ code, entryId, directory, left, onDeleted, onOpenExternal }: {
  code: string;
  entryId: number;
  directory?: RecipientDirectory;
  left: SidePanel;
  onDeleted: () => void;
  onOpenExternal: (entry: CaseCorrespondenceEntry, version: CorrespondenceVersion, snapshot?: boolean) => void;
}) {
  const { message, modal } = AntApp.useApp();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [tab, setTab] = useState("details");
  const [text, setText] = useState("");
  const [adding, setAdding] = useState<"text" | "file">();
  const [link, setLink] = useState<{ kind: RecordKind; request?: number }>();
  const requests = useLetterRequests(code, entryId);
  const query = useQuery({
    queryKey: ["case-correspondence", code, entryId],
    queryFn: () => getCaseCorrespondence(code, entryId),
    enabled: !!code && !!entryId,
  });
  const entry = query.data;
  useEffect(() => setText(entry?.body_text ?? ""), [entry?.id, entry?.body_text]);

  const refresh = () => void qc.invalidateQueries({ queryKey: ["case-correspondence", code] });
  const onError = (err: Error) => message.error(err.message);
  const update = useMutation({
    mutationFn: (patch: Record<string, unknown>) => updateCaseCorrespondence(code, entryId, patch),
    onSuccess: () => {
      refresh();
      message.success("Saved");
    },
    onError,
  });
  const remove = useMutation({
    mutationFn: () => deleteCaseCorrespondence(code, entryId),
    onSuccess: () => {
      refresh();
      message.success("Deleted the letter");
      onDeleted();
    },
    onError,
  });

  if (!entry) {
    return (
      <Workspace id="correspondence" left={left}>
        <PageHeader lead={<BackToList code={code} />} title="Letter" />
        {query.isError ? <Alert type="error" showIcon title={query.error.message} /> : <Skeleton active className="letter-section" />}
      </Workspace>
    );
  }

  const versions = entry.versions ?? [];
  const current = versions.find((v) => v.is_current) ?? versions.at(-1);
  const restricted = !!current?.evidence && "restricted" in current.evidence;
  const file = current?.evidence && "label" in current.evidence ? current.evidence : null;
  const fileUrl = file ? correspondenceFileUrl(code, entry.id, file) : null;
  const changed = text !== (entry.body_text ?? "");
  const canLink = requests.requests.length > 0;
  const day = entry.sent_on ?? entry.signed_on ?? entry.correspondence_date;

  return (
    <Workspace id="correspondence" left={left} limits={{ right: { def: 340, min: 300 } }} right={{
      label: "Letter details",
      activeTab: tab,
      onTabChange: setTab,
      tabs: [
        { key: "details", label: "Details", children: (
          <LetterDetailsTab code={code} entry={entry} directory={directory} update={update} onError={onError} />
        ) },
        { key: "versions", label: "Versions", children: (
          <LetterVersionsTab code={code} entry={entry} onUpload={() => setAdding("file")} onOpenExternal={onOpenExternal} />
        ) },
        { key: "activity", label: "Activity", children: <LetterActivityTab code={code} data={requests} /> },
      ],
    }}>
      <PageHeader lead={<BackToList code={code} />} title={entry.subject}
        sub={[entry.channel_label, entry.status_label + (day ? ` ${formatDate(day)}` : "")].join(" · ")}
        actions={
          <>
            {current && !restricted && (
              <Button icon={<EditOutlined />} title="Open in Word or your default app" onClick={() => onOpenExternal(entry, current)}>
                Open in Word
              </Button>
            )}
            {canLink && <Button type="primary" icon={<LinkOutlined />} onClick={() => setLink({ kind: "response" })}>Link a reply</Button>}
            <MoreMenu label="More actions for this letter" items={[
              { key: "docx", label: "Download as Word", icon: <DownloadOutlined />,
                onSelect: () => saveFile(correspondenceDownloadUrl(code, entry.id)) },
              ...(entry.source_email ? [{ key: "email", label: `Open email ${entry.source_email.label}`, icon: <MailOutlined />,
                onSelect: () => navigate(correspondenceUrl(code, entry.source_email!.label)) }] : []),
              { key: "record", label: "Link a reply or a copy…", icon: <LinkOutlined />,
                onSelect: () => setLink({ kind: canLink ? "response" : "acknowledgment" }) },
              { type: "divider" },
              { key: "delete", label: "Delete…", icon: <DeleteOutlined />, danger: true, onSelect: () => modal.confirm({
                title: "Delete this letter?", content: entry.subject, okText: "Delete", okButtonProps: { danger: true },
                onOk: () => remove.mutateAsync().catch(() => undefined),
              }) },
            ]} />
          </>
        } />
      <div className="letter-page">
        <div className="letter-stages" role="list" aria-label="Versions of this letter">
          {versions.map((v, i) => (
            <Fragment key={v.id}>
              {i > 0 && <ArrowRightOutlined className="letter-stage-arrow" aria-hidden />}
              <div role="listitem" className={`letter-stage${v === current ? " is-current" : ""}`} aria-current={v === current ? "step" : undefined}>
                {v.stage === "sent_copy" ? <SendOutlined aria-hidden /> : v === current && v.stage === "draft" ? <EditOutlined aria-hidden />
                  : <CheckCircleOutlined aria-hidden />}
                <div>
                  <div className="letter-strong">{v.stage_label}</div>
                  <div className="letter-note num">{[`v${v.version_number}`, formatDate(v.dated_on)].filter(Boolean).join(" · ")}</div>
                </div>
              </div>
            </Fragment>
          ))}
          <span className="letter-fill" />
          <Button type="text" icon={<PlusOutlined />} onClick={() => setAdding("file")}>New version</Button>
        </div>

        <LetterRequests code={code} data={requests} sent={entry.direction === "outgoing"} onLink={(kind, request) => setLink({ kind, request })} />

        {file && (
          <section className="letter-section">
            <header className="letter-section-head">
              <h2>{current!.stage_label}</h2>
              <span className="letter-note">Version {current!.version_number} · {file.original_name}</span>
              <span className="letter-fill" />
              <RefLink to={readerUrl(code, file.label, file.version)}>Open in reader</RefLink>
            </header>
            {file.kind === "pdf" && fileUrl
              ? <Suspense fallback={<Skeleton active />}><PdfPreview file={fileUrl} /></Suspense>
              : <p className="letter-note">This kind of file has no preview here.</p>}
          </section>
        )}
        {restricted && <p className="letter-section letter-note">The current version's file is not available in this case.</p>}
        <PanelSection key={file ? "file" : "text"} title={file ? "Text written here" : "Letter text"} defaultOpen={!file}>
          <div className="letter-text">
            <Input.TextArea aria-label="Body of the new version" autoSize={{ minRows: 10 }} value={text}
              onChange={(e) => setText(e.target.value)} placeholder="Draft or revise letter text here…" />
            <div className="letter-line">
              <Button type={changed && !canLink ? "primary" : "default"} onClick={() => setAdding("text")}>Save as version {versions.length + 1}…</Button>
              {changed && <span className="letter-note" role="status">Not saved yet.</span>}
            </div>
          </div>
        </PanelSection>
      </div>
      <NewVersionModal code={code} entry={entry} from={adding} text={text} onClose={() => setAdding(undefined)} onSaved={refresh} />
      <LinkRecordModal code={code} entry={entry} data={requests} start={link} onClose={() => setLink(undefined)} />
    </Workspace>
  );
}
