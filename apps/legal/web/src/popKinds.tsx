import { lazy } from "react";
import { chatUrl, chronologyEventUrl, claimUrl, correspondenceUrl, evidenceEmailUrl, evidenceUrl, readerUrl } from "@caseorg/ui/links/urls";
import type { OpenWindow } from "@caseorg/ui/popout/PopOutProvider";
import type { PopItem, PopKinds } from "@caseorg/ui/popout/popOut";
import { closeSeparateWindow, isDesktopApp, openSeparateWindow } from "@caseorg/core-web/features/settings/desktopBridge";
import { AiTab } from "@caseorg/core-web/features/ai/AiTab";
import { SendToExtensionProvider } from "@caseorg/core-web/features/correspondence/sendTo";
import { readChatMessageId } from "@caseorg/core-web/features/popout/chatMessageItem";
import { PassageToolProvider } from "@caseorg/core-web/features/reader/PassageToolProvider";
import { PropositionFromPassage } from "@caseorg/legal-web/features/analysis/matrix/PropositionFromPassage";
import { useCalendarSendTo } from "@caseorg/legal-web/features/correspondence/useCalendarSendTo";
import { personUrl } from "@caseorg/legal-web/features/popout/urls";
import { AiWaitingTray } from "@caseorg/legal-web/features/suggestions/AiWaitingTray";
import { usePopTitle } from "@caseorg/ui/popout/popOut";

const FilePop = lazy(() => import("@caseorg/core-web/features/popout/FilePop"));
const NotePop = lazy(() => import("@caseorg/core-web/features/popout/NotePop"));
const EmailPop = lazy(() => import("@caseorg/core-web/features/popout/EmailPop"));
const EvidenceEmailPop = lazy(() => import("@caseorg/core-web/features/popout/EvidenceEmailPop"));
const ChatMessagePop = lazy(() => import("@caseorg/core-web/features/popout/ChatMessagePop"));
const EventPop = lazy(() => import("@caseorg/core-web/features/popout/EventPop"));
const PersonPop = lazy(() => import("@caseorg/legal-web/features/popout/PersonPop"));
const ClaimPop = lazy(() => import("@caseorg/legal-web/features/popout/ClaimPop"));

function AiPop({ item }: { item: PopItem }) {
  usePopTitle({ title: "AI" });
  return <div className="ws-inspector"><AiTab code={item.code} waiting={<AiWaitingTray code={item.code} />} /></div>;
}

/** A window is outside the pages, so what this product adds to Send to and to a passage's actions is supplied here too. */
function LegalEmailPop({ item }: { item: PopItem }) {
  return <SendToExtensionProvider use={useCalendarSendTo}><EmailPop item={item} /></SendToExtensionProvider>;
}
function LegalChatMessagePop({ item }: { item: PopItem }) {
  return <PassageToolProvider createProposition={PropositionFromPassage}><ChatMessagePop item={item} /></PassageToolProvider>;
}

function chatMessageUrl({ code, id }: PopItem) {
  const at = readChatMessageId(id);
  return at ? chatUrl(code, at.label, { v: at.v, gen: at.gen, msg: at.seq }) : `/c/${encodeURIComponent(code)}/chats`;
}

const inCase = (item: PopItem, path: string) => `/c/${encodeURIComponent(item.code)}/${path}`;

/** What can leave its place for a window of its own, and what each window shows. Tables, maps and timelines stay pages. */
export const POP_KINDS: PopKinds = {
  file: {
    name: "File", width: 620, Content: FilePop, openLabel: "Open in reader",
    url: (i) => evidenceUrl(i.code, i.id), openUrl: (i) => readerUrl(i.code, i.id, null, null),
  },
  note: { name: "Note", width: 480, Content: NotePop, openLabel: "Open as a full page", url: (i) => inCase(i, `notes/${i.id}`) },
  email: { name: "Email", width: 640, Content: LegalEmailPop, openLabel: "Open in Correspondence", url: (i) => correspondenceUrl(i.code, i.id) },
  "evidence-email": { name: "Email", width: 560, Content: EvidenceEmailPop, openLabel: "Open in Email", url: (i) => evidenceEmailUrl(i.code, i.id) },
  "chat-message": { name: "Message", width: 440, Content: LegalChatMessagePop, openLabel: "Open in Chats", url: chatMessageUrl },
  event: { name: "Event", width: 460, Content: EventPop, openLabel: "Open in Chronology", url: (i) => chronologyEventUrl(i.code, i.id) },
  person: { name: "Person", width: 460, Content: PersonPop, openLabel: "Open in People", url: (i) => personUrl(i.code, i.id) },
  claim: { name: "Claim", width: 440, Content: ClaimPop, openLabel: "Open the claim", url: (i) => claimUrl(i.code, i.id) },
  ai: { name: "AI", width: 420, Content: AiPop, openLabel: "Open the case", url: (i) => inCase(i, "case") },
};

/** The desktop app makes its own windows; a browser uses pop-ups (undefined: the provider's own way). */
export const openPopWindow: OpenWindow | undefined = isDesktopApp()
  ? (url, _name, size) => openSeparateWindow(url, size).then(() => true, () => false)
  : undefined;
export const closePopWindow = (url: string) => { if (isDesktopApp()) void closeSeparateWindow(url).catch(() => undefined); };
