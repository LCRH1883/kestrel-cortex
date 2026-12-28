import {
  CheckSquareOutlined,
  CopyOutlined,
  ExportOutlined,
  FileOutlined,
  FolderOpenOutlined,
  FolderOutlined,
  RedoOutlined,
  RollbackOutlined,
  TagOutlined,
} from "@caseorg/ui/icons";
import { App, Modal } from "antd";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { copyText, openInNewTab } from "../evidence/evidenceMenus";
import { MoveToCase, useRemoveFromCase } from "../correspondence/MoveToCase";
import { AssignForm } from "./AssignForm";
import { useRetryJob } from "./useRetryJob";
import { INTAKE_STATUS, type InboxRow, type IntakeStatus } from "./types";
import { NEW_PLACE } from "../settings/newWindow";

/**
 * Right-click menu of inbox rows: open for triage, assign, open where it is already assigned,
 * review status, retry processing, tick for bulk actions, copy label. On a ticked row while
 * several are ticked, assign and status act on the whole selection, as the toolbar does.
 */
export function useInboxRowMenu(a: {
  multipleCases?: boolean;
  checked: number[];
  setChecked: (ids: number[]) => void;
  openRow: (id: number) => void;
  setStatus: (ids: number[], status: IntakeStatus) => void;
  /** The rows on screen (correspondence: File in a case needs them). */
  rows?: InboxRow[];
  /** The item in a proceeding's evidence register. */
  inProceeding: (code: string, row: InboxRow) => string;
  /** The one case a row seems to belong to, and filing it there. */
  suggested?: { code: (row: InboxRow) => string | undefined; file: (row: InboxRow, code: string) => void };
}) {
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const { bind, menu } = useContextMenuAt();
  const remove = useRemoveFromCase();
  const [assigning, setAssigning] = useState<{ ids: number[]; title: string } | null>(null);
  const retry = useRetryJob();

  function itemsFor(r: InboxRow): ContextMenuItem[] {
    const ticked = a.checked.includes(r.id);
    const many = ticked && a.checked.length > 1;
    const ids = many ? a.checked : [r.id];
    const destination = a.multipleCases ? "cases" : "a case";
    const codes = [...new Set(r.proceedings.filter((g) => g.status === "approved").map((g) => g.code))];
    // Correspondence is filed in cases (with its attachments); a file is filed in a case.
    const verb = "File";
    const fits = many ? undefined : a.suggested?.code(r);
    const items: ContextMenuItem[] = [
      { key: "open", label: "Open", icon: <FileOutlined />, onSelect: () => a.openRow(r.id) },
      ...(fits ? [{
        key: "file-suggested", label: `File in ${fits} (suggested)`, icon: <FolderOpenOutlined />, onSelect: () => a.suggested!.file(r, fits),
      }] : []),
      {
        key: "assign",
        label: a.multipleCases
          ? many ? `File ${ids.length} selected in a case…` : "File in a case…"
          : many ? `File ${ids.length} selected in ${destination}…` : `File in ${destination}…`,
        icon: <FolderOutlined />,
        onSelect: () =>
          setAssigning({
            ids,
            title: a.multipleCases
              ? many ? `File ${ids.length} items in a case` : `File ${r.label} in a case`
              : many ? `${verb} ${ids.length} items in ${destination}` : `${verb} ${r.label} in ${destination}`,
          }),
      },
    ];
    for (const c of codes)
      items.push({ key: `in-${c}`, label: `Open in ${c}`, icon: <FolderOutlined />, onSelect: () => navigate(a.inProceeding(c, r)) });
    if (a.multipleCases && !many)
      for (const c of codes)
        items.push({
          key: `remove-${c}`,
          label: `Remove from ${c}`,
          icon: <RollbackOutlined />,
          onSelect: () =>
            modal.confirm({
              title: `Remove ${r.label} from ${c}?`,
              content: codes.length > 1
                ? "It stays in the other cases. Its attachments leave with it."
                : "It goes back to Inbox → Mail (To file). Its attachments go with it.",
              okText: "Remove",
              onOk: () => remove.mutateAsync({ code: c, label: r.label }),
            }),
        });
    if (codes.length === 1)
      items.push({
        key: "in-tab",
        label: `Open in ${codes[0]} in new ${NEW_PLACE}`,
        icon: <ExportOutlined />,
        onSelect: () => openInNewTab(a.inProceeding(codes[0], r)),
      });
    items.push({ type: "divider" });
    const statuses: ContextMenuItem[] = INTAKE_STATUS.filter(
      // as the toolbar's bulk status menu: no "classified" in bulk; a single row skips its own status
      (s) => (many ? s.value !== "classified" : s.value !== r.status),
    ).map((s) => ({ key: `status-${s.value}`, label: s.label, onSelect: () => a.setStatus(ids, s.value) }));
    if (statuses.length && !a.multipleCases)
      items.push({ key: "status", label: many ? `Set ${ids.length} to` : "Set status", icon: <TagOutlined />, children: statuses });
    if (r.processing?.can_retry)
      items.push({ key: "retry", label: "Retry processing", icon: <RedoOutlined />, onSelect: () => retry.mutate(r.processing!.id) });
    items.push(
      {
        key: "tick",
        label: ticked ? "Untick" : "Tick for bulk actions",
        icon: <CheckSquareOutlined />,
        onSelect: () => a.setChecked(ticked ? a.checked.filter((x) => x !== r.id) : [...a.checked, r.id]),
      },
      { type: "divider" },
      { key: "copy-label", label: "Copy label", icon: <CopyOutlined />, onSelect: () => copyText(message, r.label, "Label") },
    );
    return items;
  }

  const nodes: ReactNode = (
    <>
      {menu}
      <Modal
        open={!!assigning}
        title={assigning?.title}
        footer={null}
        onCancel={() => setAssigning(null)}
        destroyOnHidden
      >
        {assigning && a.multipleCases && a.rows && (
          <MoveToCase
            rows={a.rows.filter((row) => assigning.ids.includes(row.id))}
            onDone={() => {
              if (assigning.ids.length > 1) a.setChecked([]);
              setAssigning(null);
            }}
          />
        )}
        {assigning && !a.multipleCases && (
          <AssignForm
            ids={assigning.ids}
            onDone={() => {
              if (assigning.ids.length > 1) a.setChecked([]);
              setAssigning(null);
            }}
          />
        )}
      </Modal>
    </>
  );

  return { rowProps: (r: InboxRow) => bind(() => itemsFor(r)), itemsFor, nodes };
}
