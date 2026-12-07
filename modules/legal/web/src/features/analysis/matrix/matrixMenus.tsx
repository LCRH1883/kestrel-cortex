import { DeleteOutlined, EditOutlined, FileTextOutlined, PlusOutlined, SwapOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp } from "antd";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { claimUrl } from "@caseorg/ui/links/urls";
import { apiDelete } from "../../claims/legalApi";
import { copyItem, copyLinkItem, newTabItem, type MenuKit } from "../../claims/menuKit";
import { analysisApi, ROLE_OPTIONS, type ElementRow, type LinkRole, type LinkRow, type MatrixClaim } from "../api";
import type { Mode } from "./Inspector";
import type { Selection } from "./IssueMatrix";

/** A form the row menu asks the inspector to open, once the row it belongs to is selected. */
export interface MatrixRequest {
  sel: Selection;
  mode: Mode;
  n: number;
}

/** Role change, unlink and delete of a proposition: shared by the inspector's buttons and the row menu. */
export function usePropositionActions(code: string, onSelect: (s: Selection) => void) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const invalidate = () => qc.invalidateQueries({ queryKey: ["matrix", code] });
  const role = useMutation({
    mutationFn: ({ link, r }: { link: LinkRow; r: LinkRole }) => analysisApi.updateLink(code, link.link_id, { role: r }),
    onSuccess: invalidate,
    onError: (e: Error) => message.error(e.message),
  });
  const unlink = useMutation({
    mutationFn: (link: LinkRow) => apiDelete(`proceedings/${code}/analysis/proposition-links/${link.link_id}`),
    onSuccess: () => {
      invalidate();
      onSelect({ kind: "claim" });
    },
  });
  const remove = useMutation({
    mutationFn: (localId: string) => apiDelete(`proceedings/${code}/analysis/propositions/${encodeURIComponent(localId)}`),
    onSuccess: () => {
      invalidate();
      qc.invalidateQueries({ queryKey: ["propositions", code] });
      onSelect({ kind: "claim" });
    },
    onError: (e: Error) => message.error(e.message),
  });
  return {
    setRole: (link: LinkRow, r: LinkRole) => role.mutate({ link, r }),
    unlink: (link: LinkRow) => unlink.mutate(link),
    remove: (localId: string) => remove.mutate(localId),
  };
}

export type PropositionActions = ReturnType<typeof usePropositionActions>;

const usesOf = (l: LinkRow) => {
  const c = l.proposition.counts;
  return c.supports.uses + c.contradicts.uses + c.context.uses;
};

/** The menu of a proposition row in the matrix. Confirmations match the inspector's. */
export function propositionItems(
  kit: MenuKit,
  code: string,
  claim: MatrixClaim,
  l: LinkRow,
  a: PropositionActions & { open: () => void; ask: (mode: Mode) => void },
): ContextMenuItem[] {
  const p = l.proposition;
  const enc = encodeURIComponent;
  const link = `/c/${code}/analysis/matrix?claim=${enc(claim.local_id)}&proposition=${enc(p.local_id)}`;
  return [
    { key: "open", label: "Open details", icon: <FileTextOutlined />, onSelect: a.open },
    newTabItem(kit, link),
    { type: "divider" },
    { key: "edit", label: "Edit…", icon: <EditOutlined />, onSelect: () => a.ask({ kind: "edit" }) },
    { key: "position", label: "Add position…", icon: <PlusOutlined />, onSelect: () => a.ask({ kind: "add-position" }) },
    {
      key: "role",
      label: "Change role here",
      icon: <SwapOutlined />,
      children: ROLE_OPTIONS.filter((o) => o.value !== l.role).map(
        (o): ContextMenuItem => ({ key: `role-${o.value}`, label: o.label, onSelect: () => a.setRole(l, o.value) }),
      ),
    },
    { type: "divider" },
    copyItem(kit, "copy-id", "Copy ID and text", `${p.local_id} ${p.text}`),
    copyLinkItem(kit, link),
    { type: "divider" },
    {
      key: "unlink",
      label: "Unlink from here…",
      danger: true,
      onSelect: () =>
        kit.confirm({
          title: `Unlink ${p.local_id} from here?`,
          content: "The proposition and its sources stay.",
          okText: "Unlink",
          onOk: () => a.unlink(l),
        }),
    },
    {
      key: "delete",
      label: "Delete…",
      icon: <DeleteOutlined />,
      danger: true,
      onSelect: () =>
        kit.confirm({
          title: `Delete ${p.local_id}?`,
          content: usesOf(l) ? "Remove its linked passages first." : "It is removed from every allegation.",
          okText: "Delete",
          onOk: () => a.remove(p.local_id),
        }),
    },
  ];
}

/** The menu of an element row: details and the inspector's add/edit forms. */
export function elementItems(
  e: ElementRow,
  a: { open: () => void; ask: (mode: Mode) => void },
): ContextMenuItem[] {
  return [
    { key: "open", label: "Open details", icon: <FileTextOutlined />, onSelect: a.open },
    { type: "divider" },
    { key: "edit", label: "Edit…", icon: <EditOutlined />, onSelect: () => a.ask({ kind: "edit" }) },
    {
      key: "add-prop",
      label: "Add proposition…",
      icon: <PlusOutlined />,
      onSelect: () => a.ask({ kind: "add-proposition", elementId: e.id }),
    },
    {
      key: "add-element",
      label: "Add sub-element…",
      icon: <PlusOutlined />,
      onSelect: () => a.ask({ kind: "add-element", parentId: e.id }),
    },
  ];
}

/** The menu of the allegation row: details, the worksheet, and the inspector's add forms. */
export function claimRowItems(
  kit: MenuKit,
  code: string,
  claim: MatrixClaim,
  a: { open: () => void; worksheet: () => void; ask: (mode: Mode) => void },
): ContextMenuItem[] {
  return [
    { key: "open", label: "Open details", icon: <FileTextOutlined />, onSelect: a.open },
    { key: "worksheet", label: "Open the worksheet", icon: <FileTextOutlined />, onSelect: a.worksheet },
    newTabItem(kit, claimUrl(code, claim.local_id)),
    { type: "divider" },
    {
      key: "add-element",
      label: "Add element…",
      icon: <PlusOutlined />,
      onSelect: () => a.ask({ kind: "add-element", parentId: null }),
    },
    {
      key: "add-prop",
      label: "Add proposition…",
      icon: <PlusOutlined />,
      onSelect: () => a.ask({ kind: "add-proposition", elementId: null }),
    },
    { type: "divider" },
    copyItem(kit, "copy-id", "Copy ID and title", `${claim.local_id} ${claim.title}`),
    copyLinkItem(kit, claimUrl(code, claim.local_id)),
  ];
}
