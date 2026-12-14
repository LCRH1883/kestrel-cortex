import { CheckSquareOutlined, DownOutlined, FileAddOutlined, FolderAddOutlined, SendOutlined } from "@ant-design/icons";
import { Button, Dropdown } from "antd";
import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { correspondenceUrl, registerEvidenceUrl } from "@caseorg/ui/links/urls";
import { findMenuItem, toMenuItems, type ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { TurnIntoTaskModal } from "../tasks/TurnIntoTaskModal";
import { useCorrActions } from "./useCorrActions";

/** A piece of case correspondence (an email, a letter or an attachment) being sent somewhere else in the case. */
export interface SendTarget {
  label: string;
  /** The file version, for a letter or an attachment. */
  version?: number;
  /** Its subject or file name, the starting title for a task, a court document or a calendar date. */
  title: string;
  /** The email it came with (itself for an email); a court document records it as its source. */
  emailLabel?: string;
  isEmail: boolean;
  /** An email's attachments, offered as "Evidence, with attachments". */
  attachmentCount?: number;
}

/** What another module adds to Send to (the legal app: Calendar date…), with any dialog it needs mounted. */
export interface SendToExtension {
  items: (t: SendTarget) => ContextMenuItem[];
  node?: ReactNode;
}

export type UseSendToExtension = (code: string) => SendToExtension | null;

const Ctx = createContext<UseSendToExtension>(() => null);

export function SendToExtensionProvider({ use, children }: { use: UseSendToExtension; children: ReactNode }) {
  return <Ctx.Provider value={use}>{children}</Ctx.Provider>;
}

/**
 * Send to…: one place to take correspondence into the rest of the case. Court documents (a CD copy, with the
 * email as its source), what the app adds (a calendar date), a task, or Evidence (an EV copy). The correspondence
 * itself never changes kind. Mount `node` once where the menu is used.
 */
export function useSendTo(code: string) {
  const navigate = useNavigate();
  const actions = useCorrActions(code);
  const ext = useContext(Ctx)(code);
  const [taskFor, setTaskFor] = useState<SendTarget>();
  // Memoised: the dialog refills its fields whenever `defaults` changes identity.
  const defaults = useMemo(
    () =>
      taskFor && {
        title: `Follow up: ${taskFor.title || taskFor.label}`,
        source_kind: "correspondence" as const,
        source_label: taskFor.label,
        source_url: correspondenceUrl(code, taskFor.emailLabel ?? taskFor.label),
        correspondence_label: taskFor.label,
      },
    [taskFor, code],
  );

  /** The Send to entries for one item; `extra` goes after Task (e.g. Binder… on an email). */
  function items(t: SendTarget, extra: ContextMenuItem[] = []): ContextMenuItem[] {
    return [
      {
        key: "send-court",
        label: "Court documents…",
        icon: <FileAddOutlined />,
        onSelect: () => navigate(registerEvidenceUrl(code, t.label, t.emailLabel ?? t.label)),
      },
      ...(ext?.items(t) ?? []),
      { key: "send-task", label: "Task…", icon: <CheckSquareOutlined />, onSelect: () => setTaskFor(t) },
      ...extra,
      { type: "divider" },
      {
        key: "send-evidence",
        label: "Evidence (a copy)…",
        icon: <FolderAddOutlined />,
        onSelect: () => (t.isEmail ? actions.markEmailAsEvidence(t.label) : actions.markFileAsEvidence(t.label, t.version)),
      },
      ...(t.isEmail && t.attachmentCount
        ? [
            {
              key: "send-evidence-all",
              label: "Evidence, with attachments…",
              icon: <FolderAddOutlined />,
              onSelect: () => actions.markEmailAsEvidence(t.label, true),
            },
          ]
        : []),
    ];
  }

  /** "Send to ▸" for a right-click menu. */
  const submenu = (t: SendTarget, extra?: ContextMenuItem[]): ContextMenuItem => ({
    key: "send-to",
    label: "Send to",
    icon: <SendOutlined />,
    children: items(t, extra),
  });

  const node = (
    <>
      {ext?.node}
      <TurnIntoTaskModal code={code} open={!!taskFor} onClose={() => setTaskFor(undefined)} defaults={defaults} />
    </>
  );
  return { items, submenu, node };
}

/** The "Send to ▾" button on a toolbar or a row. */
export function SendToButton({ items, label = "Send to", ariaLabel }: { items: ContextMenuItem[]; label?: string; ariaLabel?: string }) {
  return (
    <Dropdown
      trigger={["click"]}
      menu={{
        items: toMenuItems(items),
        onClick: ({ key }) => {
          const item = findMenuItem(items, key);
          if (item && !("type" in item)) item.onSelect?.();
        },
      }}
    >
      <Button size="small" icon={<SendOutlined />} aria-label={ariaLabel}>
        {label} <DownOutlined />
      </Button>
    </Dropdown>
  );
}
