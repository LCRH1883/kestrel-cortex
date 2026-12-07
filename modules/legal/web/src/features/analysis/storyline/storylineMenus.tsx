import { DeleteOutlined, EditOutlined, FileSearchOutlined, FileTextOutlined, FieldTimeOutlined } from "@ant-design/icons";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { chronologyEventUrl, claimUrl } from "@caseorg/ui/links/urls";
import { copyItem, copyLinkItem, newTabItem, tidy, type MenuKit } from "../../claims/menuKit";
import type { PatternMemberRow, PatternSummary, StorylineItem } from "./types";

type Go = (path: string) => void;

/** A pattern in the Focus panel: focus the storyline on it, open it elsewhere, copy. */
export function patternItems(
  kit: MenuKit,
  code: string,
  x: PatternSummary,
  o: { href: string; onFocus: () => void; go: Go },
): ContextMenuItem[] {
  return tidy([
    { key: "focus", label: `Focus on ${x.local_id}`, icon: <FileTextOutlined />, onSelect: o.onFocus },
    newTabItem(kit, o.href),
    !!x.claim && {
      key: "claim",
      label: `Open allegation ${x.claim}`,
      icon: <FileTextOutlined />,
      onSelect: () => o.go(claimUrl(code, x.claim!)),
    },
    { type: "divider" },
    copyLinkItem(kit, o.href),
    copyItem(kit, "copy-id", `Copy ${x.local_id}`, x.local_id),
    copyItem(kit, "copy-label", "Copy name", `${x.local_id} · ${x.label}`),
  ]);
}

/** A member row of a pattern: the row's Edit / Remove, plus show, open and copy. */
export function memberItems(
  kit: MenuKit,
  code: string,
  m: PatternMemberRow,
  o: {
    onSelect?: () => void;
    incidentHref: (localId: string) => string;
    sourceHref?: string;
    onEdit: () => void;
    onRemove: () => unknown;
    go: Go;
  },
): ContextMenuItem[] {
  const t = m.target;
  const open = t.kind === "event" ? chronologyEventUrl(code, t.id) : o.incidentHref(t.local_id);
  const text = t.kind === "event" ? `${t.date_label || "Undated"} · ${t.description}` : `${t.local_id} · ${t.label}`;
  return tidy([
    !!o.onSelect && { key: "show", label: "Show on the storyline", icon: <FieldTimeOutlined />, onSelect: o.onSelect },
    {
      key: "open",
      label: t.kind === "event" ? "Open the event in the chronology" : `Open ${t.local_id}`,
      icon: <FileTextOutlined />,
      onSelect: () => o.go(open),
    },
    newTabItem(kit, open),
    !!o.sourceHref && {
      key: "source",
      label: "Open the cited passage",
      icon: <FileSearchOutlined />,
      onSelect: () => o.go(o.sourceHref!),
    },
    { type: "divider" },
    { key: "edit", label: "Edit…", icon: <EditOutlined />, onSelect: o.onEdit },
    { type: "divider" },
    copyItem(kit, "copy-text", "Copy member", `${text} (${m.relation_label})`),
    { type: "divider" },
    {
      key: "remove",
      label: "Remove from pattern…",
      icon: <DeleteOutlined />,
      danger: true,
      onSelect: () =>
        kit.confirm({
          title: "Remove this member?",
          content: "Only its place in the pattern is removed; the record itself is untouched.",
          okText: "Remove",
          onOk: o.onRemove,
        }),
    },
  ]);
}

/** An item on the storyline (undated list): select it, open its event, copy. */
export function itemItems(
  kit: MenuKit,
  code: string,
  it: StorylineItem,
  o: { onSelect: () => void; href: string; go: Go },
): ContextMenuItem[] {
  return tidy([
    { key: "select", label: "Show details", icon: <FileTextOutlined />, onSelect: o.onSelect },
    newTabItem(kit, o.href),
    {
      key: "chronology",
      label: "Open in the chronology",
      icon: <FieldTimeOutlined />,
      onSelect: () => o.go(chronologyEventUrl(code, it.event_id)),
    },
    { type: "divider" },
    copyLinkItem(kit, o.href),
    copyItem(kit, "copy-text", "Copy event", `${it.date_label || "Undated"} · ${it.label}`),
  ]);
}
