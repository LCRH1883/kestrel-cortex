import type { ReactNode } from "react";
import { ClockCircleOutlined, InboxOutlined, MailOutlined, QuestionCircleOutlined, SendOutlined } from "@caseorg/ui/icons";
import type { RequestMark } from "./requestWords";
import "./requests.css";

const ICON: Record<RequestMark["kind"], ReactNode> = {
  overdue: <ClockCircleOutlined aria-hidden />, them: <InboxOutlined aria-hidden />, you: <SendOutlined aria-hidden />,
  unset: <MailOutlined aria-hidden />, maybe: <QuestionCircleOutlined aria-hidden />,
};

/** What still waits on a message or letter: an icon and words. A narrow list shows the first; the title has them all. */
export function RequestMarks({ marks }: { marks: RequestMark[] }) {
  if (!marks.length) return null;
  return (
    <span className="request-marks" title={marks.map((m) => m.text).join(" · ")}>
      {marks.map((m) => <span key={m.kind} className={`request-mark request-mark--${m.kind}`}>{ICON[m.kind]}{m.text}</span>)}
    </span>
  );
}
