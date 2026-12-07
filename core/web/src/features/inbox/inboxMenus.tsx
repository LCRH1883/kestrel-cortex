import {
  CheckSquareOutlined,
  CopyOutlined,
  ExportOutlined,
  FileOutlined,
  FolderOutlined,
  RedoOutlined,
  TagOutlined,
} from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, Modal } from "antd";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { copyText, openInNewTab } from "../evidence/evidenceMenus";
import { AssignForm } from "./AssignForm";
import { INTAKE_STATUS, type InboxRow, type IntakeStatus } from "./types";

/**
 * Right-click menu of inbox rows: open for triage, assign, open where it is already assigned,
 * review status, retry processing, tick for bulk actions, copy label. On a ticked row while
 * several are ticked, assign and status act on the whole selection, as the toolbar does.
 */
export function useInboxRowMenu(a: {
  checked: number[];
  setChecked: (ids: number[]) => void;
  openRow: (id: number) => void;
  setStatus: (ids: number[], status: IntakeStatus) => void;
  /** The item in a proceeding's evidence register. */
  inProceeding: (code: string, label: string) => string;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const { bind, menu } = useContextMenuAt();
  const [assigning, setAssigning] = useState<{ ids: number[]; title: string } | null>(null);
  const retry = useMutation({
    mutationFn: (id: number) => api(`processing-jobs/${id}/retry`, { method: "POST" }),
    onSuccess: () => {
      message.success("Queued again");
      queryClient.invalidateQueries({ queryKey: ["processing-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  function itemsFor(r: InboxRow): ContextMenuItem[] {
    const ticked = a.checked.includes(r.id);
    const many = ticked && a.checked.length > 1;
    const ids = many ? a.checked : [r.id];
    const codes = [...new Set(r.proceedings.filter((g) => g.status === "approved").map((g) => g.code))];
    const items: ContextMenuItem[] = [
      { key: "open", label: "Open", icon: <FileOutlined />, onSelect: () => a.openRow(r.id) },
      {
        key: "assign",
        label: many ? `Assign ${ids.length} selected to a proceeding…` : "Assign to a proceeding…",
        icon: <FolderOutlined />,
        onSelect: () =>
          setAssigning({ ids, title: many ? `Assign ${ids.length} items to a proceeding` : `Assign ${r.label} to a proceeding` }),
      },
    ];
    for (const c of codes)
      items.push({ key: `in-${c}`, label: `Open in ${c}`, icon: <FolderOutlined />, onSelect: () => navigate(a.inProceeding(c, r.label)) });
    if (codes.length === 1)
      items.push({
        key: "in-tab",
        label: `Open in ${codes[0]} in new tab`,
        icon: <ExportOutlined />,
        onSelect: () => openInNewTab(a.inProceeding(codes[0], r.label)),
      });
    items.push({ type: "divider" });
    const statuses: ContextMenuItem[] = INTAKE_STATUS.filter(
      // as the toolbar's bulk status menu: no "classified" in bulk; a single row skips its own status
      (s) => (many ? s.value !== "classified" : s.value !== r.status),
    ).map((s) => ({ key: `status-${s.value}`, label: s.label, onSelect: () => a.setStatus(ids, s.value) }));
    if (statuses.length)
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
        {assigning && (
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

  return { rowProps: (r: InboxRow) => bind(() => itemsFor(r)), nodes };
}
