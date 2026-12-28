import { ColumnWidthOutlined, DiffOutlined, MessageOutlined } from "@caseorg/ui/icons";
import { useNavigate } from "react-router-dom";
import { chatCompareUrl, chatsUrl, chatTimelineUrl, chatUrl } from "@caseorg/ui/links/urls";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";

export type ChatView = "single" | "side" | "compare";

/** The three layouts of the Chats screen, as one menu in the page header. */
export function ChatViewMenu({ code, view, label, version, sideBySide = [] }: {
  code: string;
  view: ChatView;
  /** The filed chat on screen, kept when the layout changes. */
  label?: string;
  version?: number;
  /** Columns "Side by side" opens with. */
  sideBySide?: string[];
}) {
  const navigate = useNavigate();
  return (
    <PickMenu<ChatView> label="View" outlined value={view} options={[
      { value: "single", label: "Single chat", icon: <MessageOutlined /> },
      { value: "side", label: "Side by side", icon: <ColumnWidthOutlined /> },
      { value: "compare", label: "Compare copies", icon: <DiffOutlined /> },
    ]} onChange={(next) => {
      if (next === view) return;
      if (next === "single") navigate(label ? chatUrl(code, label, { v: version }) : chatsUrl(code));
      else if (next === "side") navigate(chatTimelineUrl(code, { sources: sideBySide }));
      else navigate(chatCompareUrl(code, { a: label ?? null }));
    }} />
  );
}
