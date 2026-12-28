import { Alert, Skeleton } from "antd";
import { useReadOnly } from "@caseorg/viewers/source/readOnly";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl } from "@caseorg/ui/links/urls";
import { usePopTitle, type PopItem } from "@caseorg/ui/popout/popOut";
import { useChatDetail, useChatMessage, type ChatRef } from "../chats/api";
import "../chats/chats.css";
import { NotForCourtTag } from "../chats/marks/CourtMarks";
import { MessagePanel } from "../chats/MessagePanel";
import { MessageNotes } from "../chats/notes/MessageNotes";
import { useChatSelection } from "../chats/useChatSelection";
import { readChatMessageId, type ChatMessageAt } from "./chatMessageItem";
import { PopProblem } from "./PopProblem";
import "./popContents.css";
import "./popPanels.css";

/** One message of a filed chat in a window of its own, as on the Message tab of Chats. For the id see chatMessageItem.ts. */
export default function ChatMessagePop({ item }: { item: PopItem }) {
  const at = readChatMessageId(item.id);
  return at ? <Message code={item.code} at={at} /> : <PopProblem missing="This window has no chat message to show." />;
}

function Message({ code, at }: { code: string; at: ChatMessageAt }) {
  const { label, seq } = at;
  const route: ChatRef = { code, label, v: at.v, gen: at.gen };
  const detail = useChatDetail(route);
  const d = detail.data;
  const generation = at.gen ?? d?.parse?.generation;
  const chat: ChatRef = { ...route, v: d?.version ?? at.v, gen: generation };
  const found = useChatMessage(chat, generation, seq, !!d);
  const m = found.data ?? undefined;
  const readOnly = useReadOnly();
  const pick = useChatSelection({ code, label, d, generation, timelineKey: `pop|${code}|${label}|${chat.v ?? ""}|${generation ?? ""}|${seq}`, readOnly });
  usePopTitle(d && {
    label: <RefLink className="id" to={chatUrl(code, d.label, { v: at.v, gen: at.gen, msg: seq })}>{d.label}</RefLink>,
    labelText: d.label,
    title: `Message ${seq}${m?.name || m?.sender ? ` from ${m.name || m.sender}` : ""}`,
  });

  if (detail.isError && !d) return <PopProblem missing={`${label} is not a chat in ${code}, or this reading of it is not available.`} error={detail.error} onRetry={() => void detail.refetch()} />;
  if (d && generation == null) return (
    <div className="pop-pad">
      <Alert type="info" showIcon title={d.pending || d.status === "pending" ? "This chat is still being read. The message shows here when it is ready." : "This chat has no reading to show a message from."} />
    </div>
  );
  if (found.isError) return <PopProblem missing={`Message ${seq} is not in ${label}.`} error={found.error} onRetry={() => void found.refetch()} />;
  if (!d || found.isPending) return <Skeleton active className="pop-pad" />;
  if (!m) return <PopProblem missing={`Message ${seq} is not in this reading of ${label}.`} />;
  const marks = pick.markIndex.get(seq)?.court?.length ?? 0;
  const only = { from: seq, to: seq };
  return (
    <div className="ws-inspector pop-details">
      {d.parse && !d.parse.current && (
        <Alert banner type="warning" title={<>From an older reading of this chat.{" "}
          <RefLink to={chatUrl(code, d.label, { v: d.version })}>Show the current reading</RefLink></>} />
      )}
      {marks > 0 && <p className="pop-line"><NotForCourtTag count={marks} /></p>}
      <MessagePanel chat={chat} detail={d} generation={generation} seq={seq} message={m}
        notes={() => pick.noteChat && (
          <MessageNotes chat={pick.noteChat} notes={pick.notes} seq={seq} readOnly={!pick.canAnnotate}
            onAddNote={() => void pick.openDialog("note", only)} onAddTag={() => void pick.openDialog("tag", only)}
            evidenceActions={pick.evidenceFor(only) ?? []} />
        )} />
      {pick.dialogs}
    </div>
  );
}
