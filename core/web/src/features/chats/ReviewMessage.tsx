import { Button, Checkbox } from "antd";
import { MessageLinks, type MessageIndex } from "./MessageLinks";
import { messageSide } from "./messageSide";
import type { Appearance } from "./PeopleColours";
import { matchedText } from "./ReviewMatches";
import { labels, type Mark, type Row } from "./reviewDraft";

/** One message of a private import: who and when above the bubble, its tick box in the margin. */
export function ReviewMessage({ code, row: r, style, query, links, mark, pick, start, onShow }: {
  code: string;
  row: Row;
  style?: Appearance;
  query: string;
  links?: ReturnType<MessageIndex["get"]>;
  mark?: Mark;
  /** Its tick box; none in an expanded ignored section. */
  pick?: { checked: boolean; onChange: (on: boolean) => void };
  /** The first message of a run being chosen, and the click that starts or finishes one. */
  start?: { from?: number; onClick: () => void };
  /** "Show in chat", in a filtered list. */
  onShow?: () => void;
}) {
  return <div className="chat-msg review-bubble" data-side={messageSide(r, style?.owner)}>
    {pick && <Checkbox aria-label={`Select message ${r.seq}`} checked={pick.checked} onChange={e => pick.onChange(e.target.checked)} />}
    <header className="chat-head" title={`Message #${r.seq}`}>
      <strong className="chat-sender">{matchedText(r.sender, query) || (r.kind === "system" ? "System" : "No sender")}</strong>
      {style?.person && style.person !== r.sender && <span>{matchedText(style.person, query)}</span>}
      <time className="num" title={r.time}>{pick && r.day ? r.clock || r.time : r.time}</time>
      {mark && <span>{labels[mark]}</span>}
      <MessageLinks code={code} seq={r.seq} style={style} links={links} />
      {onShow && <Button type="link" size="small" onClick={onShow}>Show in chat</Button>}
      {start && <Button className="review-start" type="link" size="small" onClick={start.onClick}>
        {start.from === r.seq ? "Start line" : start.from ? "Finish" : "Start here"}</Button>}
    </header>
    <div className="chat-body">
      <div className="chat-bubble" data-colour={style?.colour}><div className="chat-text" dir="auto">{matchedText(r.body, query)}</div></div>
    </div>
  </div>;
}
