import { ExportOutlined, FileSearchOutlined, FileTextOutlined } from "@ant-design/icons";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { authorityUrl, claimUrl } from "@caseorg/ui/links/urls";
import { copyItem, newTabItem, tidy, type MenuKit } from "../../claims/menuKit";
import type { Proposal, ResearchHit } from "./types";

type Go = (path: string) => void;

/** A CanLII search result: read it here, open the saved authority or CanLII, copy the citation. */
export function hitItems(kit: MenuKit, code: string, h: ResearchHit, o: { onRead: () => void; go: Go }): ContextMenuItem[] {
  return tidy([
    { key: "read", label: "Read here", icon: <FileSearchOutlined />, onSelect: o.onRead },
    !!h.existing && {
      key: "saved",
      label: `Open saved authority ${h.existing.citation}`,
      icon: <FileTextOutlined />,
      onSelect: () => o.go(authorityUrl(code, h.existing!.id)),
    },
    !!h.existing && newTabItem(kit, authorityUrl(code, h.existing.id)),
    !!h.canlii_url && {
      key: "canlii",
      label: "Open on CanLII",
      icon: <ExportOutlined />,
      onSelect: () => window.open(h.canlii_url, "_blank", "noopener,noreferrer"),
    },
    { type: "divider" },
    copyItem(kit, "copy-citation", "Copy citation", h.citation),
    copyItem(kit, "copy-full", "Copy name and citation", `${h.name}, ${h.citation}`),
  ]);
}

/** An AI-proposed authority: review it, open what it is about, copy. */
export function proposalItems(
  kit: MenuKit,
  code: string,
  p: Proposal,
  o: { onReview: () => void; go: Go },
): ContextMenuItem[] {
  return tidy([
    { key: "review", label: "Review", icon: <FileSearchOutlined />, onSelect: o.onReview },
    p.authority_id != null && {
      key: "saved",
      label: "Open the saved authority",
      icon: <FileTextOutlined />,
      onSelect: () => o.go(authorityUrl(code, p.authority_id!)),
    },
    !!p.claim && {
      key: "claim",
      label: `Open allegation ${p.claim.local_id}`,
      icon: <FileTextOutlined />,
      onSelect: () => o.go(claimUrl(code, p.claim!.local_id)),
    },
    { type: "divider" },
    copyItem(kit, "copy-citation", "Copy citation", p.citation),
    !!p.name && copyItem(kit, "copy-full", "Copy name and citation", `${p.name}, ${p.citation}`),
  ]);
}
