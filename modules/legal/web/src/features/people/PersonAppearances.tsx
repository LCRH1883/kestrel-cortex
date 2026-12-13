import { useQuery } from "@tanstack/react-query";
import { Alert, Skeleton } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatsUrl, chatUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { peopleAcrossApi, type CaseAppearances, type ChatAppearance } from "./api";
import { monthName, namedInWords, plural } from "./words";

/**
 * Where the person appears in the chats of each case: messages they sent and how often they are named. Only chats
 * the case can see are counted (the server decides); a chat in the Inbox is not here until it is added to a case.
 */
export function PersonAppearances({ partyId, caseCode }: { partyId: number; caseCode?: string }) {
  const found = useQuery({
    queryKey: ["person-chat-appearances", partyId, caseCode ?? "all"],
    queryFn: () => peopleAcrossApi.appearances(partyId, caseCode),
  });
  if (found.isPending) return <Skeleton active paragraph={{ rows: 3 }} />;
  if (found.isError) return <Alert type="error" showIcon message="Could not load where this person appears." />;
  const cases = caseCode ? found.data.cases.filter((c) => c.code === caseCode) : found.data.cases;
  return (
    <>
      <h2 className="pw-h">{caseCode ? "Appearances in this case" : "Appearances by case"}</h2>
      <p className="pw-note">
        Messages count when the sender is linked to this person: a sender name you linked, or a verified number or
        account. Only chats {caseCode ? "this case" : "each case"} can see are counted.
      </p>
      {cases.length === 0 && <p className="pw-empty">Not a person of this case, so nothing is counted.</p>}
      {cases.map((c) => (
        <PanelSection key={c.code} title={c.label} extra={<span className="pw-sum">{caseSummary(c)}</span>}>
          {c.chats.length === 0 ? (
            <p className="pw-empty">
              No messages from them and no names found in the chats of this case.{" "}
              <RefLink to={chatsUrl(c.code)}>Open the chats of this case</RefLink>
            </p>
          ) : (
            <ul className="pw-chats">
              {c.chats.map((chat) => (
                <ChatRow key={chat.label} code={c.code} chat={chat} />
              ))}
            </ul>
          )}
        </PanelSection>
      ))}
    </>
  );
}

function caseSummary(c: CaseAppearances): string {
  const parts = [c.messages ? `${plural(c.messages, "message")} sent` : "", namedInWords(c.mentions)].filter(Boolean);
  return parts.join(" · ") || "No appearances";
}

function ChatRow({ code, chat }: { code: string; chat: ChatAppearance }) {
  const named = namedInWords(chat.mentions);
  const only = chat.senders.length === 1 ? chat.senders[0].name : null;
  const most = Math.max(1, ...chat.months.map((m) => m.messages));
  return (
    <li>
      <div className="pw-chat-line">
        <span className="pw-chat-title">
          <span className="id">{chat.label}</span> {chat.title !== chat.label && chat.title}
          <span className="muted"> · {chat.platform_label}</span>
        </span>
        <RefLink
          to={chatUrl(code, chat.label, { sender: only })}
          title={only ? `Open this chat at the messages from ${only}` : "Open this chat"}
        >
          Open
        </RefLink>
      </div>
      <div className="pw-chat-facts">
        {chat.messages > 0 ? (
          <span>
            {plural(chat.messages, "message")} sent
            {chat.first_at && (
              <>
                {", "}
                {formatDate(chat.first_at) === formatDate(chat.last_at)
                  ? `on ${formatDate(chat.first_at)}`
                  : `${formatDate(chat.first_at)} to ${formatDate(chat.last_at)}`}
              </>
            )}
          </span>
        ) : (
          <span>No messages sent</span>
        )}
        {named && <span>{named.charAt(0).toUpperCase() + named.slice(1)}</span>}
      </div>
      {chat.senders.length > 0 && (
        <ul className="pw-senders" aria-label="Sender names counted as this person">
          {chat.senders.map((s) => (
            <li key={`${s.name}|${s.phone}`}>
              as{" "}
              <RefLink to={chatUrl(code, chat.label, { sender: s.name })} title={`Open the messages from ${s.name}`}>
                {s.name}
              </RefLink>
              {s.phone && <span className="num"> {s.phone}</span>}
              <span className="muted"> · {s.by_label} · {plural(s.messages, "message")}</span>
            </li>
          ))}
        </ul>
      )}
      {chat.months.length > 0 && (
        <table className="pw-months">
          <caption>Messages sent by month (the chat's own clock)</caption>
          <tbody>
            {chat.months.map((m) => (
              <tr key={m.month}>
                <th scope="row">{monthName(m.month)}</th>
                <td className="num">{m.messages.toLocaleString("en-CA")}</td>
                <td aria-hidden>
                  <span className="pw-bar" style={{ width: `${Math.max(2, Math.round((m.messages / most) * 100))}%` }} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </li>
  );
}
