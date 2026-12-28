import { createContext, useContext, type ComponentType, type ReactNode } from "react";
import "./drafts.css";

/** What the product says above an open note or draft (e.g. about the AI run that wrote it). Never part of its text or its print. */
type Notice = ComponentType<{ code: string; id: number }>;
const NoticeContext = createContext<Notice | null>(null);

export function DraftNoticeProvider({ notice, children }: { notice: Notice; children: ReactNode }) {
  return <NoticeContext.Provider value={notice}>{children}</NoticeContext.Provider>;
}

export function DraftNotice(props: { code: string; id: number }) {
  const Notice = useContext(NoticeContext);
  return Notice && <Notice {...props} />;
}
