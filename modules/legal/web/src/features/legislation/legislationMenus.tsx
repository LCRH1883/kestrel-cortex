import { CopyOutlined, ExportOutlined, FileTextOutlined, LinkOutlined, PushpinOutlined } from "@caseorg/ui/icons";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { legislationUrl } from "@caseorg/ui/links/urls";
import { absoluteUrl, openInNewTab, useCopy } from "../authorities/authorityMenus";
import type { InstrumentRow } from "./api";
import { OPEN_NEW } from "@caseorg/core-web/features/settings/newWindow";

/** "Criminal Code, R.S.C. 1985, c. C-46" (title, then citation when known). */
export function instrumentCitation(title: string, citation?: string) {
  return [title, citation].filter(Boolean).join(", ");
}

/** "Criminal Code, R.S.C. 1985, c. C-46, s. 718". */
export function sectionCitation(title: string, citation: string | undefined, label: string) {
  return `${instrumentCitation(title, citation)}, s. ${label}`;
}

/** A section as a menu needs it: where it is and how to cite it. */
export interface SectionRef {
  id: number;
  label: string;
  title: string;
  citation?: string;
}

/** Context menus of the instrument list, the contents and search hits. */
export function useLegislationMenus(
  code: string,
  a: {
    openInstrument: (id: number) => void;
    openSection: (id: number) => void;
    pinSection: (id: number) => void;
    noteSection: (id: number) => void;
  },
) {
  const copy = useCopy();

  const instrument = (r: InstrumentRow): ContextMenuItem[] => {
    const title = r.short_title || r.code;
    const url = legislationUrl(code, { inst: r.id });
    return [
      { key: "open", label: "Open", onSelect: () => a.openInstrument(r.id) },
      { key: "tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => openInNewTab(url) },
      { type: "divider" },
      { key: "cite", label: "Copy citation", icon: <CopyOutlined />, onSelect: () => copy(instrumentCitation(title, r.citation), "Citation") },
      { key: "link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => copy(absoluteUrl(url), "Link") },
    ];
  };

  const section = (s: SectionRef): ContextMenuItem[] => {
    const url = legislationUrl(code, { section: s.id });
    return [
      { key: "open", label: "Open", onSelect: () => a.openSection(s.id) },
      { key: "tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => openInNewTab(url) },
      { type: "divider" },
      { key: "pin", label: "Pin to an argument or allegation…", icon: <PushpinOutlined />, onSelect: () => a.pinSection(s.id) },
      { key: "note", label: `Add note for ${code}…`, icon: <FileTextOutlined />, onSelect: () => a.noteSection(s.id) },
      { type: "divider" },
      { key: "cite", label: "Copy citation", icon: <CopyOutlined />, onSelect: () => copy(sectionCitation(s.title, s.citation, s.label), "Citation") },
      { key: "link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => copy(absoluteUrl(url), "Link") },
    ];
  };

  return { instrument, section };
}
