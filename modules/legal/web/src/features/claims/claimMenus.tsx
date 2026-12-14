import {
  ApartmentOutlined,
  CheckOutlined,
  DeleteOutlined,
  EditOutlined,
  FilePdfOutlined,
  FileTextOutlined,
  LinkOutlined,
  PartitionOutlined,
  PlusOutlined,
} from "@ant-design/icons";
import { useNavigate, useParams } from "react-router-dom";
import type { ClaimRow } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { argumentUrl, claimUrl, readerUrl } from "@caseorg/ui/links/urls";
import { copyItem, copyLinkItem, newTabItem, tidy, useMenuKit, type MenuKit } from "./menuKit";
import { locatorOf } from "./EvidenceUses";
import type { ArgumentRow, UseWithPaper } from "./legalApi";

/** The menu of an allegation row (claims workbench and evidence matrix lists). */
export function useClaimRowMenu(fallbackCode: string, onSelect: (localId: string) => void) {
  const { code = fallbackCode } = useParams();
  const navigate = useNavigate();
  const kit = useMenuKit();
  const enc = encodeURIComponent;
  return (c: ClaimRow): ContextMenuItem[] => [
    { key: "open", label: "Open", icon: <FileTextOutlined />, onSelect: () => onSelect(c.local_id) },
    newTabItem(kit, claimUrl(code, c.local_id)),
    { type: "divider" },
    {
      key: "matrix",
      label: "Open in evidence matrix",
      icon: <ApartmentOutlined />,
      onSelect: () => navigate(`/c/${code}/analysis/matrix?claim=${enc(c.local_id)}`),
    },
    {
      key: "proof",
      label: "Open proof map",
      icon: <PartitionOutlined />,
      onSelect: () => navigate(`/c/${code}/analysis/proof?claim=${enc(c.local_id)}`),
    },
    { type: "divider" },
    copyItem(kit, "copy-id", "Copy ID and title", `${c.local_id} ${c.title}`),
    copyLinkItem(kit, claimUrl(code, c.local_id)),
  ];
}

/** A linked passage as one line of text: "EV-0042 v1 · PDF p. 5". */
const passageRef = (u: UseWithPaper) => `${u.label} v${u.version} · ${locatorOf(u)}`;
const passageReader = (code: string, u: UseWithPaper) => readerUrl(code, u.label, u.version, u.page_start, { anchor: u.anchor_id });

/** Open the passage beside the worksheet, in the reader, or in a new tab; copy its reference, quote or link. */
function passageItems(kit: MenuKit, code: string, u: UseWithPaper, openHere: () => void, openReader: () => void) {
  return [
    {
      key: "open",
      label: u.page_start ? `Open at p. ${u.page_start}` : "Open passage",
      icon: <FilePdfOutlined />,
      onSelect: openHere,
    },
    { key: "reader", label: "Open in the reader", icon: <FileTextOutlined />, onSelect: openReader },
    newTabItem(kit, passageReader(code, u)),
    { type: "divider" },
    copyItem(kit, "copy-ref", "Copy reference", passageRef(u)),
    copyItem(kit, "copy-quote", "Copy quote", u.quote),
    copyLinkItem(kit, passageReader(code, u)),
  ] satisfies ContextMenuItem[];
}

/** Evidence tab: one linked passage. Removing asks the same question as the row's own button. */
export function evidenceUseItems(
  kit: MenuKit,
  code: string,
  u: UseWithPaper,
  a: { openHere: () => void; openReader: () => void; remove: () => void },
): ContextMenuItem[] {
  return tidy([
    ...passageItems(kit, code, u, a.openHere, a.openReader),
    { type: "divider" },
    {
      key: "remove",
      label: "Remove link…",
      icon: <DeleteOutlined />,
      danger: true,
      disabled: !u.can_delete,
      reason: "Only the person who linked this passage can remove it",
      onSelect: () =>
        kit.confirm({
          title: "Remove this link?",
          content: "The passage stays in the source; only the link to this allegation is removed.",
          okText: "Remove",
          onOk: a.remove,
        }),
    },
  ]);
}

/** Arguments tab: one argument. */
export function argumentItems(
  kit: MenuKit,
  code: string,
  arg: ArgumentRow,
  a: {
    open: () => void;
    setStatus: (s: "draft" | "final") => void;
    link: () => void;
    cite: () => void;
    remove: () => void;
  },
): ContextMenuItem[] {
  const next = arg.status === "final" ? "draft" : "final";
  return [
    { key: "open", label: "Open in Authorities", icon: <FileTextOutlined />, onSelect: a.open },
    newTabItem(kit, argumentUrl(code, arg.id)),
    { type: "divider" },
    {
      key: "status",
      label: next === "final" ? "Mark as final" : "Mark as draft",
      icon: next === "final" ? <CheckOutlined /> : <EditOutlined />,
      onSelect: () => a.setStatus(next),
    },
    { key: "link", label: "Link evidence…", icon: <LinkOutlined />, onSelect: a.link },
    { key: "cite", label: "Cite authority…", icon: <PlusOutlined />, onSelect: a.cite },
    { type: "divider" },
    copyItem(kit, "copy-title", "Copy title", arg.title),
    copyLinkItem(kit, argumentUrl(code, arg.id)),
    { type: "divider" },
    {
      key: "delete",
      label: "Delete argument…",
      icon: <DeleteOutlined />,
      danger: true,
      onSelect: () =>
        kit.confirm({
          title: "Delete this argument?",
          content: "Its evidence and authority links go with it; the evidence and authorities stay.",
          okText: "Delete",
          onOk: a.remove,
        }),
    },
  ];
}

/** Arguments tab: a passage linked to one argument. */
export function argumentEvidenceItems(
  kit: MenuKit,
  code: string,
  u: UseWithPaper,
  a: { openHere: () => void; openReader: () => void; unlink: () => void },
): ContextMenuItem[] {
  return [
    ...passageItems(kit, code, u, a.openHere, a.openReader),
    { type: "divider" },
    {
      key: "unlink",
      label: "Unlink from argument…",
      icon: <DeleteOutlined />,
      danger: true,
      onSelect: () => kit.confirm({ title: "Unlink this passage from the argument?", okText: "Unlink", onOk: a.unlink }),
    },
  ];
}
