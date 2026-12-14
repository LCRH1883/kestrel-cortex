import { FileTextOutlined, PlusOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Drawer } from "antd";
import { useMemo, useState } from "react";
import type { CorrespondenceExtension } from "@caseorg/core-web/features/correspondence/extension";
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
import { CorrespondenceDetailPanel } from "./CorrespondenceDetailPanel";
import { LetterTemplatesPanel } from "./LetterTemplatesPanel";
import { NewCorrespondenceDrawer } from "./NewCorrespondenceDrawer";

const KEY = /^letter-(\d+)$/;

/**
 * Letters written in the app, on the case's one Correspondence screen: New letter, Templates, the letters listed
 * beside the case's mail, and a letter's own panel (parties, drafts and signed copies, Word download).
 * An email tracked with From/To and receipt dates opens here too (from the email's Track button); the email itself
 * stays in the mail list, so it is not listed twice.
 */
export function useCaseLetters(code: string, open: (key?: string) => void): CorrespondenceExtension | null {
  const { message } = AntApp.useApp();
  const qc = useQueryClient();
  const [newOpen, setNewOpen] = useState(false);
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [templateForNew, setTemplateForNew] = useState<LetterTemplate | null>(null);

  const recipients = useQuery({ queryKey: ["correspondence-recipients", code], queryFn: () => getRecipients(code), enabled: !!code });
  const templates = useQuery({ queryKey: ["letter-templates", code], queryFn: () => listLetterTemplates(code), enabled: !!code });
  const entries = useQuery({ queryKey: ["case-correspondence", code], queryFn: () => listCaseCorrespondence(code), enabled: !!code });

  const rows = useMemo(
    () =>
      (entries.data?.items ?? [])
        .filter((e) => !e.source_email)
        .map((e) => ({
          key: `letter-${e.id}`,
          title: e.subject,
          date: e.correspondence_date,
          secondary: [
            e.channel_label,
            e.status_label,
            `${participantSummary(e.from_entries) || "—"} → ${participantSummary(e.to_entries) || "—"}`,
          ].join(" · "),
        }))
        .sort((a, b) => (b.date ?? "").localeCompare(a.date ?? "")),
    [entries.data],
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
    title: "Letters written here",
    rows,
    actions: (
      <>
        <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => { setTemplateForNew(null); setNewOpen(true); }}>
          New letter
        </Button>
        <Button size="small" icon={<FileTextOutlined />} onClick={() => setTemplatesOpen(true)}>
          Templates
        </Button>
      </>
    ),
    detail: (key) => {
      const m = KEY.exec(key);
      if (!m) return null;
      return (
        <CorrespondenceDetailPanel
          key={key}
          code={code}
          entryId={Number(m[1])}
          directory={recipients.data}
          onDeleted={() => open()}
          onOpenExternal={openExternal}
        />
      );
    },
    nodes: (
      <>
        <NewCorrespondenceDrawer
          code={code}
          open={newOpen}
          onClose={() => setNewOpen(false)}
          directory={recipients.data}
          templates={templates.data ?? []}
          initialTemplate={templateForNew}
          onCreated={(created) => open(`letter-${created.id}`)}
        />
        <Drawer open={templatesOpen} onClose={() => setTemplatesOpen(false)} title="Letter templates" size={720} destroyOnHidden>
          <LetterTemplatesPanel
            code={code}
            directory={recipients.data}
            onUseTemplate={(tpl) => {
              setTemplateForNew(tpl);
              setTemplatesOpen(false);
              setNewOpen(true);
            }}
          />
        </Drawer>
      </>
    ),
  };
}
