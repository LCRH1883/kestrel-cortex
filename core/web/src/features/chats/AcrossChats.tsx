import { CombinedEvidence, type useCombinedSelection } from "./CombinedEvidence";
import { useMemo, useState } from "react";
import { Alert, App as AntApp, Button, Checkbox, Input, Pagination, Select, Spin } from "antd";
import { useQuery } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatsUrl, chatTimelineUrl, chatUrl } from "@caseorg/ui/links/urls";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { ColumnWidthOutlined, CopyOutlined, MessageOutlined } from "@caseorg/ui/icons";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { privateLabel } from "./privateColumns";
import { PersonFilter, personNames } from "./PersonFilter";
import { matchedText } from "./ReviewMatches";
import { plural } from "./format";
import "./review.css";

type Chat = { key: string; title: string } & (
  { review: number; revision: number } | { label: string; v: number; gen: number }
);
type Person = { value: string; label: string; aliases: string[]; count: number; chats: number };
type Row = { owner: boolean; seq: number; sender: string; time: string; body: string; person: string };
type Results = {
  chats: Chat[];
  people: Person[];
  groups: (Chat & { count: number; rows: Row[] })[];
  total: number;
  matched: number;
  page_size: number;
};
type Search = { chats: string[]; people: string[]; q: string; page: number };

export function acrossUrl(code: string, people: string[] = []) {
  const params = new URLSearchParams({ across: "1" });
  if (people.length) params.set("person", people.join(","));
  return chatsUrl(code) + "?" + params;
}

/** The chat's column name in the side-by-side timeline. */
const columnOf = (chat: Chat) => "review" in chat ? privateLabel(chat.review) : chat.label;

const source = (chat: Chat) => "review" in chat ? "Private import" : `Filed · ${chat.label}`;

export function AcrossChats({ code, people, selection }: {
  code: string;
  people: string[];
  selection: ReturnType<typeof useCombinedSelection>;
}) {
  const location = useLocation();
  const navigate = useNavigate();
  const { message } = AntApp.useApp();
  const { chats = [], q = "", page = 1 } = location.state?.across ?? {};
  const filters: Search = { chats, people, q, page };
  const [text, edit] = useState<string>(q);
  function update(patch: Partial<Search>) {
    const next = { ...filters, page: 1, ...patch };
    navigate(acrossUrl(code, next.people), { replace: true, state: { across: next } });
  }
  const path = `proceedings/${code}/chats/across`;
  const { data: catalog, error, isPending, isPlaceholderData } = useQuery<Results>({
    queryKey: [path, filters], gcTime: 0, retry: false, placeholderData: previous => previous,
    queryFn: ({ signal }) => api<Results>(path, { method: "POST", body: JSON.stringify(filters), signal }),
  });
  const data = isPlaceholderData ? undefined : catalog;
  const colours = useQuery({
    queryKey: [`proceedings/${code}/chats/colours`],
    queryFn: () => api<{ id: number; colour: string }[]>(`proceedings/${code}/chats/colours`),
  });
  const options = useMemo(() => {
    const palette = new Map(colours.data?.map(p => ["p" + p.id, p.colour]));
    return (catalog?.people ?? []).map(p => ({
      value: p.value, label: p.label, colour: palette.get(p.value), count: p.count,
      detail: [...p.aliases, plural(p.chats, "chat"), plural(p.count, "message")].join(" · "),
    })).sort((a, b) => a.label.localeCompare(b.label));
  }, [catalog, colours.data]);
  const participants = new Map(options.map(o => [o.value, o]));
  return <section className="review-pane across-chats">
    <Toolbar>
      <h2 className="chat-title">Search across chats</h2>
      <span className="muted num">{data && `${plural(data.total, "message")} in ${plural(data.matched, "chat")}`}</span>
    </Toolbar>
    <div className="across-controls">
      <Input.Search placeholder="Search messages" aria-label="Search across chat messages"
        maxLength={300} allowClear value={text} onChange={e => edit(e.target.value)}
        onSearch={term => update({ q: term.trim() })} />
      <PersonFilter options={options} value={people} onChange={keys => update({ people: keys })} />
      <Select mode="multiple" aria-label="Choose chats" placeholder="All chats" allowClear
        maxTagCount="responsive" showSearch={{ optionFilterProp: "label" }}
        options={catalog?.chats.map(c => ({ value: c.key, label: `${c.title} · ${source(c)}` }))}
        value={chats} onChange={keys => update({ chats: keys })} />
      {!!(people.length || chats.length || q) && <Button type="text" onClick={() => {
        edit(""); update({ people: [], chats: [], q: "" });
      }}>Clear filters</Button>}
    </div>
    <p className="chat-filterbar">
      {data && !!people.length && <b>{personNames(options, people)}</b>}
      <span>Your private imports and visible filed chats. Blocked sections and flagged evidence are excluded.</span>
    </p>
    {(isPending || isPlaceholderData) && <Spin />}
    {error && <Alert type="error" title={error.message} />}
    <div className="chat-stage">
    {data && <div className="review-scroll" key={location.key}>
      {!data.groups.length && <p className="chat-pad">No messages match these filters.</p>}
      {data.groups.map(chat => {
        const reading = "review" in chat ? chat.revision : chat.gen;
        const selected = new Set(selection.groups.find(g => g.key === chat.key && g.reading === reading)?.seqs);
        const visible = chat.rows.map(row => row.seq);
        const checked = visible.filter(seq => selected.has(seq)).length;
        return <section key={chat.key} className="across-group">
          <header>
            <Checkbox checked={checked === visible.length} indeterminate={checked > 0 && checked < visible.length}
              onChange={e => selection.toggle(chat.key, reading, visible, e.target.checked)}
              aria-label={`Select visible messages in ${chat.title}`} />
            <strong>{chat.title}</strong><span>{source(chat)} · {plural(chat.count, "message")}{visible.length < chat.count && ` · ${visible.length} on this page`}</span></header>
          {chat.rows.map(row => {
            const person = participants.get(row.person);
            const target = "review" in chat ? chatsUrl(code) + `?review=${chat.review}&msg=${row.seq}`
              : chatUrl(code, chat.label, { v: chat.v, gen: chat.gen, msg: row.seq });
            // Side by side: this chat first, then the other chats in these results (at most four).
            const columns = [columnOf(chat), ...data.groups.map(columnOf).filter(c => c !== columnOf(chat))].slice(0, 4);
            return <article key={row.seq} data-selected={selected.has(row.seq)}>
              <ContextMenu label={`Actions for message ${row.seq} in ${chat.title}`} items={() => [
                { key: "open", label: "Open in chat", icon: <MessageOutlined />, onSelect: () => navigate(target) },
                { key: "side", label: "Open in side-by-side timeline", icon: <ColumnWidthOutlined />,
                  onSelect: () => navigate(chatTimelineUrl(code, { sources: columns, msg: `0:${row.seq}` })) },
                { type: "divider" as const },
                { key: "select", label: selected.has(row.seq) ? "Unselect message" : "Select message",
                  onSelect: () => selection.toggle(chat.key, reading, [row.seq], !selected.has(row.seq)) },
                { key: "copy", label: "Copy text", icon: <CopyOutlined />, onSelect: () =>
                  navigator.clipboard.writeText(`[${row.time}] ${row.sender}: ${row.body}`).then(
                    () => message.success("Text copied"), () => message.error("Could not copy the text")) },
              ]}>
              <div className="chat-msg review-bubble" data-side={row.owner ? "right" : "left"}>
                <Checkbox checked={selected.has(row.seq)}
                  aria-label={`Select message ${row.seq} from ${chat.title}`}
                  onChange={e => selection.toggle(chat.key, reading, [row.seq], e.target.checked)} />
                <header className="chat-head">
                  <strong className="chat-sender">{person?.label || row.sender}</strong>
                  {person?.label !== row.sender && <span>{row.sender}</span>}<time className="num">{row.time}</time>
                  <RefLink to={target}>Open in chat</RefLink>
                </header>
                <div className="chat-body"><div className="chat-bubble" data-colour={person?.colour}>
                  <div className="chat-text" dir="auto">{matchedText(row.body, q)}</div>
                </div></div>
              </div>
              </ContextMenu>
            </article>;
          })}
        </section>;
      })}
    </div>}
    <CombinedEvidence code={code} groups={selection.groups} change={selection.change} />
    </div>
    {data && <Pagination size="small" className="chat-side-pad" hideOnSinglePage showSizeChanger={false}
      current={page} pageSize={data.page_size} total={data.total} onChange={p => update({ page: p })} />}
  </section>;
}
