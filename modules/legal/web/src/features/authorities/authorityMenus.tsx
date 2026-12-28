import {
  BellOutlined,
  CopyOutlined,
  EditOutlined,
  ExportOutlined,
  FilePdfOutlined,
  FileTextOutlined,
  LinkOutlined,
  PlusOutlined,
} from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App } from "antd";
import { useNavigate } from "react-router-dom";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { authorityUrl, readerUrl } from "@caseorg/ui/links/urls";
import { runTreatmentCheck } from "./research/treatmentTypes";
import { isDisabled, researchError } from "./research/types";
import { absoluteUrl, copyText, openInNewTab } from "@caseorg/ui/menus/copy";
import type { AuthorityRow } from "./types";
import { OPEN_NEW } from "@caseorg/core-web/features/settings/newWindow";

/** Copy text to the clipboard and say so ("Citation copied"). */
export function useCopy() {
  const { message } = App.useApp();
  return (text: string, what: string) => copyText(message, text, what);
}

export { absoluteUrl, openInNewTab };

export function citationOf(r: { neutral_citation: string; reporter_citation: string; citation: string }) {
  return r.neutral_citation || r.reporter_citation || r.citation;
}

export interface AuthorityMenuActions {
  open: (id: number) => void;
  edit: (id: number) => void;
  addPinpoint: (id: number) => void;
  addNote: (id: number) => void;
  openTreatment: (r: AuthorityRow) => void;
}

/** The context menu of an authority in the left list: open, source, edit, notes, treatment, copy. */
export function useAuthorityMenu(code: string, a: AuthorityMenuActions) {
  const copy = useCopy();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const check = useMutation({
    mutationFn: (id: number) => runTreatmentCheck(code, id),
    onSuccess: (r, id) => {
      message.success(`Checked. ${r.citing_total} citing case(s), ${r.new_count} new.`);
      qc.invalidateQueries({ queryKey: ["treatment", code, id] });
      qc.invalidateQueries({ queryKey: ["authority", code, id] });
      qc.invalidateQueries({ queryKey: ["authorities", code] });
    },
    onError: (e) =>
      isDisabled(e)
        ? message.warning("Case-law search is off. Turn it on in Find case law, then check again.")
        : message.error(researchError(e)),
  });

  return (r: AuthorityRow): ContextMenuItem[] => {
    const cite = citationOf(r);
    const items: ContextMenuItem[] = [
      { key: "open", label: "Open", onSelect: () => a.open(r.id) },
      { key: "tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => openInNewTab(authorityUrl(code, r.id)) },
    ];
    if (r.copy) {
      const label = r.copy.label;
      items.push({
        key: "copy-doc",
        label: `Open imported copy (${label})`,
        icon: <FilePdfOutlined />,
        onSelect: () => navigate(readerUrl(code, label)),
      });
    }
    if (r.canlii_url) {
      items.push({ key: "canlii", label: "Open on CanLII", icon: <ExportOutlined />, onSelect: () => openInNewTab(r.canlii_url) });
    } else if (r.canlii_search_url) {
      items.push({ key: "canlii-search", label: "Search on CanLII", icon: <ExportOutlined />, onSelect: () => openInNewTab(r.canlii_search_url) });
    }
    items.push(
      { type: "divider" },
      { key: "edit", label: "Edit…", icon: <EditOutlined />, onSelect: () => a.edit(r.id) },
      { key: "pinpoint", label: "Add pinpoint…", icon: <PlusOutlined />, onSelect: () => a.addPinpoint(r.id) },
      { key: "note", label: `Add note for ${code}…`, icon: <FileTextOutlined />, onSelect: () => a.addNote(r.id) },
      { type: "divider" },
      { key: "treatment", label: "Open treatment list", icon: <FileTextOutlined />, onSelect: () => a.openTreatment(r) },
      {
        key: "check",
        label: "Check for citing cases",
        icon: <BellOutlined />,
        disabled: !r.neutral_citation || check.isPending,
        reason: check.isPending ? "A check is already running" : "Needs a neutral citation (e.g. 2014 SCC 71). Add one with Edit.",
        onSelect: () => check.mutate(r.id),
      },
      { type: "divider" },
      {
        key: "cite",
        label: "Copy citation",
        icon: <CopyOutlined />,
        disabled: !cite,
        reason: "This authority has no citation",
        onSelect: () => copy(cite, "Citation"),
      },
      { key: "name", label: "Copy style of cause", icon: <CopyOutlined />, onSelect: () => copy(r.style_of_cause, "Style of cause") },
      { key: "link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => copy(absoluteUrl(authorityUrl(code, r.id)), "Link") },
    );
    return items;
  };
}
