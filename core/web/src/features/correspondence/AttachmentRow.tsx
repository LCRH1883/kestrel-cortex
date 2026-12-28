import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button } from "antd";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import type { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { fileTag } from "../evidence/kinds";
import { ProcessingStatus } from "../evidence/ProcessingStatus";
import { attachmentMenuItems } from "./corrMenus";
import { BinderLocations } from "./MessageBody";
import type { useSendTo } from "./sendTo";
import { bytes, type Attachment } from "./types";
import { useCorrActions } from "./useCorrActions";

/** One attachment: its file, what can be done with it, and its reading state. */
export function AttachmentRow({
  code,
  parentLabel,
  a,
  onOpenEvidence,
  bind,
  send,
}: {
  code: string;
  parentLabel: string;
  a: Attachment;
  onOpenEvidence: (label: string) => void;
  bind: ReturnType<typeof useContextMenuAt>["bind"];
  send: ReturnType<typeof useSendTo>;
}) {
  const navigate = useNavigate();
  const { message } = AntApp.useApp();
  const actions = useCorrActions(code);
  const qc = useQueryClient();
  const letter = useMutation({
    mutationFn: (is_letter: boolean) => api(
      `proceedings/${encodeURIComponent(code)}/correspondence/${encodeURIComponent(parentLabel)}/parts/${encodeURIComponent(a.path)}/letter`,
      { method: "PATCH", body: JSON.stringify({ is_letter }) },
    ),
    onSuccess: async (_, marked) => {
      await qc.invalidateQueries({ queryKey: ["correspondence", code] });
      message.success(marked ? "Added to Letters." : "Removed from Letters. The attachment stays in the email.");
    },
    onError: (err) => message.error(err instanceof ApiError ? err.message : "Could not update Letters."),
  });
  const letterAction = a.is_letter === undefined ? undefined : {
    label: a.is_letter ? "Unmark as letter" : "Mark as letter",
    onSelect: () => letter.mutate(!a.is_letter),
  };
  const open = () => {
    if (a.kind === "pdf") navigate(`/c/${code}/read/${a.label}?v=${a.version}`);
    else if (a.kind === "email") navigate(`/c/${code}/correspondence/${a.label}`);
    else onOpenEvidence(a.label);
  };
  // An attached message is an email of its own; a file keeps the email it came with as its source.
  const target = {
    label: a.label,
    version: a.version,
    title: a.filename,
    emailLabel: a.kind === "email" ? a.label : parentLabel,
    isEmail: a.kind === "email",
  };
  const menuItems = () => attachmentMenuItems(code, a, {
    letterAction: letter.isPending ? undefined : letterAction,
    onOpen: open,
    onDetails: () => onOpenEvidence(a.label),
    sendTo: send.submenu(target),
    onDelete: () => actions.deleteItem(a.label, "The attachment"),
    message,
  });
  return (
    <div
      className="corr-att"
      {...bind(menuItems)}
    >
      <span className="file-tag">{a.kind === "email" ? "Email" : fileTag(a.filename, a.kind)}</span>
      <RefLink to={a.kind === "email" ? correspondenceUrl(code, a.label) : evidenceUrl(code, a.label)}>{a.label}</RefLink>
      <span className="corr-att-name">
        <span className="corr-cut" title={a.filename}>{a.filename}</span>
        <span className="corr-note num">
          {[a.role === "inline" && "Inline", a.role === "embedded_message" && "Attached message", bytes(a.size), a.is_letter && "Letter",
            `Occurrence ${a.occurrence}`].filter(Boolean).join(" · ")}
          {(a.binder_locations?.length ?? 0) > 0 && <> · <BinderLocations code={code} locs={a.binder_locations!} /></>}
        </span>
      </span>
      <ProcessingStatus run={a.extraction} code={code} label={a.label} version={a.version} compact />
      <Button size="small" onClick={open} aria-label={`Open ${a.filename}`}>Open</Button>
      <MoreMenu label={`More actions for ${a.filename}`} items={menuItems()} />
    </div>
  );
}
