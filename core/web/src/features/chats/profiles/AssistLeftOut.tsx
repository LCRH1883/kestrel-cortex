import { WarningOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl } from "@caseorg/ui/links/urls";
import type { ChatRef } from "../api";
import type { AssistRun } from "../types";
import { leftOutLines, SHOWN } from "./assistLeftOutWords";
import "../../ai/leftOutNote.css";

/** With an AI's answer about a chat: the messages, names or lines whose words it was not given. */
export function AssistLeftOut({ chat, left }: { chat: ChatRef; left: AssistRun["checks"]["left_out"] }) {
  const words = leftOutLines(left);
  const messages = left?.messages ?? [];
  if (!words.length) return null;
  return (
    <div className="lon" role="note">
      <WarningOutlined aria-hidden />
      <div>
        <p><strong>Warning.</strong> {words.join(" ")}</p>
        {messages.length > 0 && (
          <p>
            Read {messages.length === 1 ? "message " : "messages "}
            {messages.slice(0, SHOWN).map((n, i) => (
              <span key={n}>{i > 0 && ", "}<RefLink to={chatUrl(chat.code, chat.label, { v: chat.v, msg: n })}>{n}</RefLink></span>
            ))}
            {messages.length > SHOWN && ` and ${messages.length - SHOWN} more`}
          </p>
        )}
        <p className="lon-limits">The app finds common wordings of such text, not every one.</p>
      </div>
    </div>
  );
}
