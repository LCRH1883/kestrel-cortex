import { CopyOutlined, ExportOutlined, EyeOutlined, LinkOutlined, PlusOutlined, ShareAltOutlined } from "@caseorg/ui/icons";
import type { App } from "antd";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import type { ChronEvent } from "./types";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";
import { OPEN_NEW } from "../settings/newWindow";

type MessageInstance = ReturnType<typeof App.useApp>["message"];

const copyText = (message: MessageInstance, text: string, what = "Text") => sharedCopy(message, text, what);

/**
 * The context menu of a chronology event row: open it, the event panel's own actions (Add account,
 * Also in <case>), then copy. "Also in" only lists cases the event is not linked to yet.
 */
export function eventMenuItems(
  code: string,
  e: ChronEvent,
  others: { code: string; title: string }[],
  a: { onOpen: () => void; onAddAccount: () => void; onShare: (to: string) => void; message: MessageInstance },
): ContextMenuItem[] {
  const url = chronologyEventUrl(code, e.id);
  const inCase = e.cases.includes(code);
  const shareTargets = others.filter((p) => !e.cases.includes(p.code));
  return [
    { key: "open", label: "Open", icon: <EyeOutlined />, onSelect: a.onOpen },
    { key: "tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => window.open(url, "_blank", "noopener") },
    { type: "divider" },
    {
      key: "account",
      label: "Add account",
      icon: <PlusOutlined />,
      disabled: !inCase,
      reason: `This event is not linked to ${code}`,
      onSelect: a.onAddAccount,
    },
    ...(inCase && shareTargets.length
      ? [
          {
            key: "share",
            label: "Also in",
            icon: <ShareAltOutlined />,
            children: shareTargets.map((p) => ({
              key: `share-${p.code}`,
              label: `${p.code} · ${p.title}`,
              onSelect: () => a.onShare(p.code),
            })),
          },
        ]
      : []),
    { type: "divider" },
    {
      key: "copy",
      label: "Copy text",
      icon: <CopyOutlined />,
      onSelect: () => copyText(a.message, `${e.date_label}: ${e.description}`, "Text"),
    },
    { key: "link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => copyText(a.message, window.location.origin + url, "Link") },
  ];
}
