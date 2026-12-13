import { useQueryClient } from "@tanstack/react-query";
import { App } from "antd";
import {
  deleteDocument,
  deleteDraft,
  deleteVersionFile,
  markAsEvidence,
  removeVersion,
  updateRegisterVersion,
} from "./api";
import type { RegisterDraft, RegisterFamilyDetail, RegisterVersion, RegisterVersionFile } from "./types";

type Doc = { id: number; display_label: string };

/**
 * What can be done to a court document and the lines of its thread. Deleting is one confirm: no reason, never
 * refused. Files go to the Trash, where a mis-click can be restored.
 */
export function useCourtDocActions(code: string, opts: { onDocumentDeleted?: (id: number) => void } = {}) {
  const qc = useQueryClient();
  const { message, modal } = App.useApp();

  function refresh(updated?: RegisterFamilyDetail) {
    if (updated) qc.setQueryData(["register-detail", code, updated.id], updated);
    void qc.invalidateQueries({ queryKey: ["register", code] });
    void qc.invalidateQueries({ queryKey: ["register-detail", code] });
    void qc.invalidateQueries({ queryKey: ["evidence", code] });
    void qc.invalidateQueries({ queryKey: ["court-timeline", code] });
  }

  function confirm(title: string, content: string, okText: string, run: () => Promise<unknown>) {
    modal.confirm({
      title,
      content,
      okText,
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await run();
        } catch (e) {
          message.error((e as Error).message);
        }
      },
    });
  }

  function documentGone(id: number) {
    qc.removeQueries({ queryKey: ["register-detail", code, id] });
    refresh();
    opts.onDocumentDeleted?.(id);
  }

  return {
    refresh,

    deleteDocument(doc: Doc) {
      confirm(`Delete “${doc.display_label}”?`,
        "Its versions, drafts and files are deleted. The files go to the Trash, where you can restore them.",
        "Delete", async () => {
          await deleteDocument(code, doc.id);
          message.success(`Deleted ${doc.display_label}`);
          documentGone(doc.id);
        });
    },

    deleteVersion(doc: Doc, v: RegisterVersion) {
      confirm(`Delete version ${v.version_number}${v.title ? ` (${v.title})` : ""}?`,
        "Its file goes to the Trash, where you can restore it.", "Delete", async () => {
          const res = await removeVersion(code, doc.id, v.id);
          message.success(`Version ${v.version_number} deleted`);
          if ("deleted_document" in res) documentGone(doc.id);
          else refresh(res);
        });
    },

    deleteDraft(doc: Doc, d: RegisterDraft) {
      confirm(`Delete the draft “${d.title}”?`, "Its file goes to the Trash, where you can restore it.", "Delete",
        async () => {
          refresh(await deleteDraft(code, doc.id, d.id));
          message.success("Draft deleted");
        });
    },

    deleteFile(doc: Doc, f: RegisterVersionFile) {
      confirm(`Delete ${f.file.original_name}?`, "The file goes to the Trash, where you can restore it.", "Delete",
        async () => {
          refresh(await deleteVersionFile(code, doc.id, f.version_id, f.id));
          message.success("File deleted");
        });
    },

    async makeCurrent(doc: Doc, v: RegisterVersion) {
      try {
        refresh(await updateRegisterVersion(code, doc.id, v.id, { make_current: true }));
        message.success(`Version ${v.version_number} is now the current version`);
      } catch (e) {
        message.error((e as Error).message);
      }
    },

    async markAsEvidence(label: string, version?: number | null) {
      try {
        const res = await markAsEvidence(code, label, version);
        void qc.invalidateQueries({ queryKey: ["evidence", code] });
        message.success(`Copied into Evidence as ${res.label}. ${label} stays as it is.`);
      } catch (e) {
        message.error((e as Error).message);
      }
    },
  };
}
