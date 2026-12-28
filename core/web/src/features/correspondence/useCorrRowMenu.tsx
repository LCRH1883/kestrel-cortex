import { App as AntApp } from "antd";
import { useNavigate } from "react-router-dom";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { messageMenuItems } from "./corrMenus";
import type { CorrRow } from "./corrRows";
import { useRemoveFromCase } from "./MoveToCase";
import type { useSendTo } from "./sendTo";
import { useCorrActions } from "./useCorrActions";

/** The right-click menu of a message's row, in the list and beside an open message. */
export function useCorrRowMenu(code: string, selected: string | undefined, onOpen: (label: string) => void,
  sendTo: ReturnType<typeof useSendTo>["submenu"]) {
  const { message, modal } = AntApp.useApp();
  const { bind, menu } = useContextMenuAt();
  const navigate = useNavigate();
  const remove = useRemoveFromCase();
  const leave = (label: string) => {
    if (label === selected) navigate(`/c/${code}/correspondence`);
  };
  const actions = useCorrActions(code, leave);
  const rowProps = (row: CorrRow) => {
    if (row.kind !== "message") return {};
    const r = row.message;
    const isEmail = r.type === "email";
    return bind(() => messageMenuItems(code, r, {
      onOpen: () => onOpen(r.label),
      sendTo: sendTo({
        label: r.label, title: r.subject || r.label, emailLabel: isEmail ? r.label : undefined, isEmail,
        attachmentCount: r.attachment_count,
      }),
      onRemove: () => modal.confirm({
        title: `Remove ${r.label} from ${code}?`,
        content: "It goes back to Inbox → Mail (To file) unless another case has it. Its attachments go with it.",
        okText: "Remove",
        onOk: () => remove.mutateAsync({ code, label: r.label }).then(() => leave(r.label)),
      }),
      onDelete: () => actions.deleteItem(r.label, isEmail ? "The email" : "The document"),
      message,
    }));
  };
  return { rowProps, menu };
}
