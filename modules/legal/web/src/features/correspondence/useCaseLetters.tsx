import { ClockCircleOutlined, FileTextOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Drawer } from "antd";
import { useMemo, useState } from "react";
import type { CorrespondenceExtension, CorrespondenceExtraRow } from "@caseorg/core-web/features/correspondence/extension";
import { isDesktopApp, openInDefaultApp } from "@caseorg/core-web/features/settings/desktopBridge";
import {
  correspondenceFileUrl,
  uploadCorrespondenceVersion,
  getRecipients,
  listCaseCorrespondence,
  listLetterTemplates,
  participantSummary,
  type CaseCorrespondenceEntry,
  type CorrespondenceVersion,
  type LetterTemplate,
} from "./api";
import { LetterScreen } from "./LetterScreen";
import { LetterTemplates } from "./LetterTemplates";
import { NewCorrespondenceDrawer } from "./NewCorrespondenceDrawer";
import { OutstandingRequests } from "./OutstandingRequests";
import { useEmailRequests } from "./useEmailRequests";
import "./letters.css";

const KEY = /^letter-(\d+)$/;

/**
 * Letters written in the app, on the case's one Correspondence screen: New letter, Templates, Outstanding requests, the
 * letters listed among the case's mail, and a letter's own screen (parties, requests, drafts and signed copies).
 * An email tracked with From/To and receipt dates opens here too (from the email's Track button); the email itself
 * stays in the mail list, so it is not listed twice.
 */
export function useCaseLetters(code: string, open: (key?: string) => void, writtenQuery: string): CorrespondenceExtension | null {
  const { message } = AntApp.useApp();
  const qc = useQueryClient();
  const [newOpen, setNewOpen] = useState(false);
  const [requestsOpen, setRequestsOpen] = useState(false);
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [templateForNew, setTemplateForNew] = useState<LetterTemplate | null>(null);

  const recipients = useQuery({ queryKey: ["correspondence-recipients", code], queryFn: () => getRecipients(code), enabled: !!code });
  const templates = useQuery({ queryKey: ["letter-templates", code], queryFn: () => listLetterTemplates(code), enabled: !!code });
  const entries = useQuery({
    queryKey: ["case-correspondence", code, "written", writtenQuery],
    queryFn: ({ signal }) => listCaseCorrespondence(code, { writtenQuery }, signal),
    enabled: !!code,
  });

  const requests = useEmailRequests(code);
  const rows = useMemo<CorrespondenceExtraRow[]>(
    () =>
      (entries.data?.items ?? [])
        .filter((e) => !e.source_email)
        .map((e) => {
          const to = participantSummary(e.to_entries), from = participantSummary(e.from_entries);
          const early = ["draft", "ready_for_signature", "signed"].includes(e.status);
          return {
            key: `letter-${e.id}`,
            title: e.subject,
            channel: e.channel,
            date: e.correspondence_date,
            way: early ? "draft" : e.direction === "outgoing" ? "outgoing" : e.direction === "incoming" ? "incoming" : "between",
            stage: early || e.status === "superseded" ? e.status_label : undefined,
            who: e.direction === "outgoing" ? `To ${to || "(no recipient)"}`
              : e.direction === "incoming" ? from || "(no sender)" : `${from || "—"} to ${to || "—"}`,
            secondary: e.first_line || `${e.channel_label} written here`,
            marks: requests.marks[`letter-${e.id}`],
          };
        }),
    [entries.data, requests.marks],
  );

  async function openExternal(entry: CaseCorrespondenceEntry, ver: CorrespondenceVersion, snapshot = false) {
    const url = correspondenceFileUrl(code, entry.id, ver.evidence, snapshot ? ver.id : undefined);
    if (!url) {
      message.error("This version is unavailable in this case.");
      return;
    }
    const ev = ver.evidence && "label" in ver.evidence ? ver.evidence : null;
    const isEditableDocx = !ev && !snapshot;
    const filename = ev?.original_name || `${entry.subject.slice(0, 60).replace(/[^\w.-]+/g, "_") || "letter"}.docx`;
    if (!isDesktopApp()) {
      window.open(url, "_blank", "noopener");
      return;
    }
    try {
      const res = await openInDefaultApp({
        url,
        filename,
        editable: isEditableDocx,
        editKey: isEditableDocx ? `corr-${code}-${entry.id}` : undefined,
        onSaveBack: isEditableDocx ? async (blob, name, key) => {
          await uploadCorrespondenceVersion(code, entry.id, new File([blob], name, { type: blob.type }), {
            stage: ver.stage,
            idempotency_key: key,
            summary: "Saved from external application",
          });
        } : undefined,
        onSaveStatus: (st) => {
          if (st.ok) {
            void qc.invalidateQueries({ queryKey: ["case-correspondence", code] });
            message.success(`Synced changes from your default app back to "${entry.subject}"`);
          } else {
            message.error(st.message, st.retrying ? 5 : 0);
          }
        },
      });
      message.success(
        res.editable ? "Opened an editable copy in your default app: saves sync back" : `Opened in your default app (${filename})`,
      );
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Could not open the file in your default app");
    }
  }

  if (!code) return null;
  return {
    rows,
    pending: entries.isPending,
    error: entries.error?.message,
    messageMarks: requests.marks,
    markFilter: requests.filter,
    messageBand: requests.band,
    messageActions: requests.actions,
    actions: (
      <>
        <Button type="text" icon={<ClockCircleOutlined />} onClick={() => setRequestsOpen(true)}>
          Outstanding requests{requests.count > 0 && <span className="ps-count num">{requests.count}</span>}
        </Button>
        <Button type="text" icon={<FileTextOutlined />} onClick={() => setTemplatesOpen(true)}>Templates</Button>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => { setTemplateForNew(null); setNewOpen(true); }}>New letter</Button>
      </>
    ),
    detail: (key, left) => {
      const m = KEY.exec(key);
      if (!m) return null;
      return (
        <LetterScreen
          key={key}
          code={code}
          entryId={Number(m[1])}
          directory={recipients.data}
          left={left}
          onDeleted={() => open()}
          onOpenExternal={openExternal}
        />
      );
    },
    nodes: (
      <>
        {requests.nodes}
        <NewCorrespondenceDrawer
          code={code}
          open={newOpen}
          onClose={() => setNewOpen(false)}
          directory={recipients.data}
          templates={templates.data ?? []}
          initialTemplate={templateForNew}
          onCreated={(created) => open(`letter-${created.id}`)}
        />
        <Drawer open={requestsOpen} onClose={() => setRequestsOpen(false)} title="Outstanding requests" destroyOnHidden>
          <OutstandingRequests code={code} onOpen={() => setRequestsOpen(false)} />
        </Drawer>
        <LetterTemplates
          code={code}
          open={templatesOpen}
          onClose={() => setTemplatesOpen(false)}
          directory={recipients.data}
          onUseTemplate={(tpl) => {
            setTemplateForNew(tpl);
            setTemplatesOpen(false);
            setNewOpen(true);
          }}
        />
      </>
    ),
  };
}
