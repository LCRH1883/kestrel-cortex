import { ArrowLeftOutlined, FlagOutlined, LockOutlined, MessageOutlined, ScheduleOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Input } from "antd";
import { useLayoutEffect, useMemo, useRef, useState, type ComponentProps } from "react";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatsUrl } from "@caseorg/ui/links/urls";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { acrossUrl } from "./AcrossChats";
import { ChatIndex, useChatIndex, type IndexFilter } from "./ChatIndex";
import { coverage } from "./format";
import { importName, useReviewImports } from "./privateColumns";
import { SourceList } from "./SourceList";

/** The left pane of the Chats screen: the chats in evidence, your own imports waiting for review, and marked sections. */
export function ChatList({ code, review, across, index, ...sources }: {
  code: string;
  /** The private import on screen. */
  review?: number;
  across: boolean;
  index: Pick<ComponentProps<typeof ChatIndex>, "onGo">;
} & ComponentProps<typeof SourceList>) {
  const navigate = useNavigate();
  const [marked, setMarked] = useState<IndexFilter>();
  const entries = useChatIndex(code).data?.entries ?? [];
  const windows = entries.filter((e) => e.kind === "scope");
  const on = windows.filter((e) => e.enabled).length;
  if (marked) return <>
    <Button type="text" className="chat-list-back" icon={<ArrowLeftOutlined />} onClick={() => setMarked(undefined)}>All chats</Button>
    <ChatIndex key={marked} code={code} show={marked} current={review ? [review] : undefined} {...index} />
  </>;
  return (
    <div className="chat-list">
      <button type="button" className="chat-list-search" aria-current={across ? "page" : undefined} onClick={() => navigate(acrossUrl(code))}>
        <SearchOutlined />Search across chats
      </button>
      <div className="chat-list-body">
        <SourceList code={code} {...sources} />
        <WaitingList code={code} selected={review} />
      </div>
      <div className="chat-list-foot">
        <button type="button" onClick={() => setMarked("all")}>
          <FlagOutlined /><span>Marked sections</span><span className="num">{entries.length - windows.length}</span>
        </button>
        <button type="button" onClick={() => setMarked("scope")}>
          <ScheduleOutlined /><span>Dates to include</span><span>{on ? `${on} on` : "Everything"}</span>
        </button>
      </div>
    </div>
  );
}

function WaitingList({ code, selected }: { code: string; selected?: number }) {
  const list = useReviewImports(code);
  const [term, search] = useListSetting("ReviewPane:term", "");
  const imports = useMemo(() => {
    const counts = new Map<string, number>();
    return [...(list.data ?? [])].reverse().map(item => {
      const name = importName(item.name);
      const ordinal = (counts.get(name) ?? 0) + 1;
      counts.set(name, ordinal);
      return { ...item, display: ordinal === 1 ? name : `${name} (${ordinal})` };
    }).reverse();
  }, [list.data]);
  const entries = imports.filter(item => [item.name, item.display].some(value =>
    value.toLowerCase().includes(term.trim().toLowerCase())));
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    box.current?.querySelector<HTMLElement>(".is-current")?.scrollIntoView({ block: "nearest" });
  }, [selected, list.data, term]);
  if (!imports.length && !list.error) return null;
  return (
    <PanelSection title="Waiting for your review" count={imports.length}>
      {list.error && <Alert type="error" title={list.error.message} />}
      {imports.length > 4 && <Input size="small" className="chat-list-find" prefix={<SearchOutlined />} allowClear value={term}
        placeholder="Find an import" onChange={e => search(e.target.value)} />}
      <div ref={box} className="review-imports">
        {entries.map(item => <RefLink key={item.id} className={`chat-row${selected === item.id ? " is-current" : ""}`}
          title={item.name} to={`${chatsUrl(code)}?review=${item.id}`}>
          <MessageOutlined />
          <span className="chat-row-title">{item.display}</span>
          <span className="chat-row-count num">{item.count.toLocaleString()}</span>
          <span className="chat-row-sub num">{coverage(item.first_day ?? null, item.last_day ?? null)}</span>
          <span className="chat-row-sub"><LockOutlined /> Only you</span>
        </RefLink>)}
        {term && !entries.length && <span className="muted">No matching imports.</span>}
      </div>
    </PanelSection>
  );
}
