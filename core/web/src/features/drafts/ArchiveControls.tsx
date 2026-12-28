import { InboxOutlined, UndoOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Popconfirm } from "antd";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { draftsApi, type DraftDetail } from "./draftsApi";

/**
 * Archive hides a note from the notes list; its saved versions are kept and it can be restored
 * (server: drafts/api.py draft_archive / draft_restore). Opening an archived note still works.
 *
 * The open note's archived state lives in its own query so archiving or restoring (here or from the
 * list) never reloads the editor.
 */
const key = (code: string, id: number) => ["draft-archived", code, id] as const;

export function useArchivedAt(code: string, draft: Pick<DraftDetail, "id" | "archived_at">): string | null {
  const q = useQuery({
    queryKey: key(code, draft.id),
    queryFn: async () => (await draftsApi.get(code, draft.id)).archived_at ?? null,
    initialData: draft.archived_at ?? null,
    staleTime: Infinity,
    gcTime: 0,
  });
  return q.data;
}

export function useSetArchived(code: string) {
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, archived }: { id: number; archived: boolean }) => draftsApi.setArchived(code, id, archived),
    onSuccess: (doc, { archived }) => {
      queryClient.setQueryData(key(code, doc.id), doc.archived_at ?? null);
      queryClient.invalidateQueries({ queryKey: ["drafts", code] });
      queryClient.invalidateQueries({ queryKey: ["notes", code] });
      message.success(archived ? `Archived: ${doc.title}` : `Restored to the list: ${doc.title}`);
    },
    onError: (err, { archived }) =>
      message.error(`Could not ${archived ? "archive" : "restore"} the note: ${err instanceof Error ? err.message : err}`),
  });
}

/** The confirmation Archive asks for, here and in the notes list's context menu. */
export const ARCHIVE_CONFIRM = {
  title: "Archive this note?",
  description: "Hidden from the list; its saved versions are kept and it can be restored.",
  okText: "Archive",
  cancelText: "Cancel",
} as const;

/** One line above the editor while the open note is archived. */
export function ArchivedLine({ code, draft }: { code: string; draft: DraftDetail }) {
  const archivedAt = useArchivedAt(code, draft);
  const setArchived = useSetArchived(code);
  if (!archivedAt) return null;
  return (
    <div className="u4-line" role="note">
      <span className="u4-line-text">
        <StatusChip>Archived</StatusChip> Hidden from the list.
      </span>
      <button
        type="button"
        className="u4-link"
        disabled={setArchived.isPending}
        onClick={() => setArchived.mutate({ id: draft.id, archived: false })}
      >
        Restore
      </button>
    </div>
  );
}

/** Archive / Restore in the Details tab. Not offered while the note is read-only (the server refuses). */
export function ArchiveAction({ code, draft }: { code: string; draft: DraftDetail }) {
  const archivedAt = useArchivedAt(code, draft);
  const setArchived = useSetArchived(code);
  if (draft.read_only) return null;
  if (archivedAt) {
    return (
      <Button
        icon={<UndoOutlined />}
        loading={setArchived.isPending}
        onClick={() => setArchived.mutate({ id: draft.id, archived: false })}
      >
        Restore to list
      </Button>
    );
  }
  return (
    <Popconfirm
      {...ARCHIVE_CONFIRM}
      onConfirm={() => setArchived.mutateAsync({ id: draft.id, archived: true }).catch(() => undefined)}
    >
      <Button icon={<InboxOutlined />} loading={setArchived.isPending}>
        Archive
      </Button>
    </Popconfirm>
  );
}
