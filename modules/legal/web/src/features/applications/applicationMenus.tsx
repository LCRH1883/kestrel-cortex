import {
  CheckOutlined,
  CheckSquareOutlined,
  DeleteOutlined,
  EditOutlined,
  EyeOutlined,
  FileTextOutlined,
  PlusOutlined,
} from "@caseorg/ui/icons";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { applicationsUrl, claimUrl, documentsUrl, taskUrl } from "@caseorg/ui/links/urls";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { copyItem, copyLinkItem, newTabItem, tidy, type MenuKit } from "../claims/menuKit";
import { formatHearingTime } from "./hearingTime";
import {
  APPLICATION_STATUS_OPTIONS,
  HEARING_STATUS_OPTIONS,
  ORDER_TERM_STATUS_OPTIONS,
  type ApplicationMaterialItem,
  type ApplicationRequestItem,
  type ApplicationSummary,
  type DeterminationItem,
  type HearingOccurrenceItem,
  type OrderTermItem,
} from "./types";

type Go = (path: string) => void;
const divider = (key: string): ContextMenuItem => ({ type: "divider", key });

/** "Set status ▸" with the current status ticked and disabled. */
export function statusSubmenu(
  options: readonly { value: string; label: string }[],
  current: string,
  onSet: (status: string) => void,
  label = "Set status",
): ContextMenuItem {
  return {
    key: "status",
    label,
    children: options.map((o) => ({
      key: `status-${o.value}`,
      label: o.label,
      icon: o.value === current ? <CheckOutlined /> : undefined,
      disabled: o.value === current,
      reason: o.value === current ? "Current status" : undefined,
      onSelect: () => onSet(o.value),
    })),
  };
}

/** An application in the list. */
export function applicationRowMenu(
  kit: MenuKit,
  code: string,
  go: Go,
  app: ApplicationSummary,
  setStatus: (status: string) => void,
): ContextMenuItem[] {
  const url = applicationsUrl(code, app.id);
  return tidy([
    { key: "open", label: "Open", icon: <EyeOutlined />, onSelect: () => go(url) },
    newTabItem(kit, url),
    divider("d-status"),
    statusSubmenu(APPLICATION_STATUS_OPTIONS, app.status, setStatus),
    divider("d-copy"),
    copyItem(kit, "copy-title", "Copy title", app.title),
    copyLinkItem(kit, url),
  ]);
}

/** An order sought (Requests tab). */
export function requestMenu(
  kit: MenuKit,
  code: string,
  go: Go,
  req: ApplicationRequestItem,
  addPosition: () => void,
): ContextMenuItem[] {
  return tidy([
    { key: "position", label: "Add respondent position…", icon: <PlusOutlined />, onSelect: addPosition },
    req.claim && { key: "claim", label: `Open allegation ${req.claim.local_id}`, onSelect: () => go(claimUrl(code, req.claim!.local_id)) },
    divider("d-copy"),
    copyItem(kit, "copy-summary", "Copy summary", req.summary),
    !!req.exact_text && copyItem(kit, "copy-text", "Copy exact wording", req.exact_text),
  ]);
}

/** A document attached to the application (Materials tab). */
export function materialMenu(
  kit: MenuKit,
  code: string,
  go: Go,
  mat: ApplicationMaterialItem,
  label: string,
  remove: () => void,
): ContextMenuItem[] {
  const url = documentsUrl(code, mat.family_id);
  return tidy([
    { key: "open", label: "Open document", icon: <FileTextOutlined />, onSelect: () => go(url) },
    newTabItem(kit, url),
    divider("d-copy"),
    copyItem(kit, "copy", "Copy document name", label),
    divider("d-remove"),
    {
      key: "remove",
      label: "Remove from application…",
      icon: <DeleteOutlined />,
      danger: true,
      onSelect: () =>
        kit.confirm({
          title: `Remove ${label} from this application?`,
          content: "The document stays in the case documents; only its link to this application is removed.",
          okText: "Remove",
          onOk: remove,
        }),
    },
  ]);
}

/** A hearing occurrence (Hearing tab). */
export function hearingMenu(
  kit: MenuKit,
  h: HearingOccurrenceItem,
  a: { edit: () => void; editing: boolean; setStatus: (status: string) => void },
): ContextMenuItem[] {
  const when = formatHearingTime(h.scheduled_for);
  const summary = [when || "Date to be set", h.duration_minutes != null ? `${h.duration_minutes} min` : "", h.location, h.judicial_officer]
    .filter(Boolean)
    .join(" · ");
  return tidy([
    {
      key: "edit",
      label: "Edit hearing…",
      icon: <EditOutlined />,
      disabled: a.editing,
      reason: a.editing ? "Already editing" : undefined,
      onSelect: a.edit,
    },
    statusSubmenu(HEARING_STATUS_OPTIONS, h.status, a.setStatus),
    divider("d-copy"),
    !!when && copyItem(kit, "copy-when", "Copy date and time", when),
    copyItem(kit, "copy-hearing", "Copy hearing details", summary),
  ]);
}

/** A recorded result (Result tab). */
export function determinationMenu(
  kit: MenuKit,
  code: string,
  go: Go,
  det: DeterminationItem,
  recordResult: () => void,
): ContextMenuItem[] {
  const dates = [
    det.pronounced_on && `Pronounced ${formatDate(det.pronounced_on)}`,
    det.entered_on && `Entered ${formatDate(det.entered_on)}`,
    det.reasons_released_on && `Reasons ${formatDate(det.reasons_released_on)}`,
  ]
    .filter(Boolean)
    .join(" · ");
  return tidy([
    !!det.order_family_id && {
      key: "order",
      label: "Open order document",
      icon: <FileTextOutlined />,
      onSelect: () => go(documentsUrl(code, det.order_family_id)),
    },
    { key: "record", label: "Record another result…", icon: <PlusOutlined />, onSelect: recordResult },
    divider("d-copy"),
    !!dates && copyItem(kit, "copy-dates", "Copy dates", dates),
    !!det.summary && copyItem(kit, "copy-summary", "Copy summary", det.summary),
  ]);
}

/** An order term of a result. */
export function termMenu(
  kit: MenuKit,
  code: string,
  go: Go,
  term: OrderTermItem,
  a: { open?: () => void; setStatus: (status: string) => void; createTask: () => void; busy: boolean },
): ContextMenuItem[] {
  const busy = a.busy ? { disabled: true, reason: "Saving…" } : {};
  return tidy([
    !!a.open && { key: "open", label: "Open as a requirement", icon: <EyeOutlined />, onSelect: a.open },
    { ...statusSubmenu(ORDER_TERM_STATUS_OPTIONS, term.status, a.setStatus), ...busy },
    term.linked_task_id
      ? {
          key: "task",
          label: `Open task #${term.linked_task_id}`,
          icon: <CheckSquareOutlined />,
          onSelect: () => go(taskUrl(code, term.linked_task_id!)),
        }
      : { key: "task", label: "Create task", icon: <CheckSquareOutlined />, ...busy, onSelect: a.createTask },
    divider("d-copy"),
    copyItem(kit, "copy-text", "Copy term wording", term.exact_text),
    !!term.due_date && copyItem(kit, "copy-due", "Copy due date", formatDate(term.due_date)),
  ]);
}
