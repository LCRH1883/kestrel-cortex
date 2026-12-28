import { useQueryClient } from "@tanstack/react-query";
import { App } from "antd";
import { api, ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceEmailUrl, evidenceUrl } from "@caseorg/ui/links/urls";

const enc = encodeURIComponent;

/**
 * Correspondence actions, each one confirm: Mark as evidence (the email stays in Correspondence; Evidence gets its own
 * copy, EV-) and Delete (to the Trash, where it can be restored). Used by the right-click menus and the toolbar.
 */
export function useCorrActions(code: string, onDeleted?: (label: string) => void) {
  const qc = useQueryClient();
  const { modal, message } = App.useApp();

  function refresh() {
    void qc.invalidateQueries({ queryKey: ["correspondence"] });
    void qc.invalidateQueries({ queryKey: ["evidence"] });
    void qc.invalidateQueries({ queryKey: ["evidence-trash", code] });
    void qc.invalidateQueries({ queryKey: ["case-correspondence", code] });
  }

  const fail = (err: unknown, what: string) => message.error(err instanceof ApiError ? err.message : `Couldn't ${what}.`);

  function markEmailAsEvidence(label: string, includeAttachments = false) {
    modal.confirm({
      title: includeAttachments ? `Make evidence copies of ${label} and its visible attachments?` : `Make an evidence copy of ${label}?`,
      content: "Evidence gets its own copy with an EV number. The original stays in Correspondence.",
      okText: includeAttachments ? "Make evidence copies" : "Make evidence copy",
      onOk: async () => {
        try {
          const res = await api<{ evidence_label: string; attachments: { evidence_label: string }[] }>(
            `proceedings/${enc(code)}/correspondence/${enc(label)}/evidence-status`,
            { method: "PATCH", body: JSON.stringify({ in_evidence: true, include_attachments: includeAttachments }) },
          );
          refresh();
          message.success(
            <>Added <RefLink to={evidenceEmailUrl(code, res.evidence_label)}>{res.evidence_label}</RefLink>
              {res.attachments.length > 0 ? ` and ${res.attachments.length} attachment(s)` : ""} to Evidence.</>,
          );
        } catch (err) {
          fail(err, "mark it as evidence");
        }
      },
    });
  }

  /** A file of the email (an attachment): copy it into Evidence. */
  function markFileAsEvidence(label: string, version?: number) {
    modal.confirm({
      title: `Make an evidence copy of ${label}?`,
      content: "Evidence gets its own copy with an EV number. The original stays in Correspondence.",
      okText: "Make evidence copy",
      onOk: async () => {
        try {
          const res = await api<{ label: string }>(`proceedings/${enc(code)}/evidence/${enc(label)}/mark-as-evidence`, {
            method: "POST",
            body: JSON.stringify({ version }),
          });
          refresh();
          message.success(<>Added <RefLink to={evidenceUrl(code, res.label)}>{res.label}</RefLink> to Evidence.</>);
        } catch (err) {
          fail(err, "mark it as evidence");
        }
      },
    });
  }

  function deleteItem(label: string, what = "it") {
    modal.confirm({
      title: `Delete ${label}?`,
      content: `${what === "it" ? "It" : what} goes to the Trash, where you can restore it.`,
      okText: "Delete",
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api(`proceedings/${enc(code)}/evidence/${enc(label)}/trash`, { method: "POST", body: JSON.stringify({}) });
          refresh();
          message.success(`${label} moved to the Trash`);
          onDeleted?.(label);
        } catch (err) {
          fail(err, "delete it");
        }
      },
    });
  }

  return { markEmailAsEvidence, markFileAsEvidence, deleteItem };
}
