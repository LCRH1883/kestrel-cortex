import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Spin } from "antd";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { useChatDetail, type ChatRef } from "../api";
import { PlatformMark, plural } from "../format";
import { LinkSender } from "../LinkSender";
import { PeopleColours, useFiledColours, usePalette } from "../PeopleColours";
import { importName, reviewMessageUrl, reviewsPath } from "../privateColumns";
import { SettingsPanel } from "../SettingsPanel";
import { SourcePanel } from "../SourcePanel";
import { timelineKeys } from "./api";
import { ClockSection } from "./SidePanel";
import type { TimelineColumn } from "./types";

/** "Link this person…" from a message's menu: the sender to open in People & colours (n: asked again). */
export interface LinkAsk {
  label: string;
  sender: string;
  /** Private imports: the sender's key (message number of their first message). */
  key?: string;
  n: number;
}

/**
 * The Chat tab of the side-by-side timeline: the chat picked at the top of its column (or the selected message's chat).
 * Its people (link senders to case people, colours, owner), its details, and its settings, as in the single chat.
 */
export function TimelineChatTab({ code, column, ask }: { code: string; column?: TimelineColumn; ask?: LinkAsk }) {
  if (!column)
    return <p className="muted chat-side-pad">Select a chat: click its name at the top of its column, or a message in it.</p>;
  const mine = ask?.label === column.label ? ask : undefined;
  return column.review != null
    ? <PrivateChat key={column.label} code={code} column={column} id={column.review} ask={mine} />
    : <FiledChat key={`${column.label}:${column.version}`} code={code} column={column} ask={mine} />;
}

function FiledChat({ code, column, ask }: { code: string; column: TimelineColumn; ask?: LinkAsk }) {
  const route: ChatRef = useMemo(() => ({ code, label: column.label, v: column.version }), [code, column.label, column.version]);
  const detail = useChatDetail(route);
  const d = detail.data;
  const people = useFiledColours(route, d);
  const { senders, openLink } = people;
  // Asked from a message: open that sender (the first sender of that name in this reading), once per ask, so the
  // senders reloading after a link does not open it again.
  const answered = useRef<LinkAsk>(undefined);
  useEffect(() => {
    if (!ask || answered.current === ask) return;
    const hit = senders.find(s => s.name === ask.sender);
    if (hit) { answered.current = ask; openLink(hit.key); }
  }, [ask, senders, openLink]);
  return <>
    <PanelSection title="Selected chat">
      <p className="ctl-chat-head">
        <span className="id">{column.label}</span> {column.title}{" "}
        <PlatformMark platform={column.platform} label={column.platform_label} />
      </p>
      <div className="ctl-chat-actions">
        {people.control}
        <RefLink to={chatUrl(code, column.label, { v: column.version, gen: column.generation ?? undefined })}>Open in single chat</RefLink>
      </div>
      {ask && !senders.some(s => s.name === ask.sender) && senders.length > 0 &&
        <Alert type="info" showIcon title={`“${ask.sender}” is not a sender in this reading. Use People & colours.`} />}
    </PanelSection>
    <ClockSection code={code} column={column} />
    {detail.isPending && <Spin className="chat-side-pad" />}
    {detail.error && <Alert type="error" title={detail.error.message} />}
    {d && <SourcePanel code={code} detail={d} onSender={() => undefined} />}
    {d && <SettingsPanel key={`${d.label}:${d.version}:${d.profile_key}:${d.self_name}`} chat={route} detail={d} />}
  </>;
}

type ReviewRow = { seq: number; sender_seq?: number; sender: string; phone?: string; handle?: string; direction?: string };
type Review = { name: string; rows: ReviewRow[]; owner_seq: number | null; links: Record<number, number>;
  filed: unknown[]; sections?: unknown[] };

function PrivateChat({ code, column, id, ask }: { code: string; column: TimelineColumn; id: number; ask?: LinkAsk }) {
  const path = `${reviewsPath(code)}/${id}`;
  const client = useQueryClient();
  // The same query as the private import itself, so both stay in step.
  const draft = useQuery({ queryKey: [path], queryFn: () => api<Review>(path) });
  const d = draft.data;
  const senders = useMemo(() => (d?.rows ?? []).filter(r => r.sender_seq === r.seq).map(r => ({
    key: String(r.seq), name: r.sender, party: d!.links[r.seq], detail: r.phone || r.handle,
  })), [d]);
  const palette = usePalette(code, senders, d?.owner_seq ? String(d.owner_seq) : undefined);
  const fixedOwner = useMemo(() => (d?.rows ?? []).some(r => r.direction === "sent"), [d]);
  const [target, setTarget] = useState<string>();
  useEffect(() => { if (ask?.key) setTarget(ask.key); }, [ask]);
  const link = useMutation({
    mutationFn: (body: { sender_seq: number | null; party?: number | null; new_person?: string }) =>
      api<Pick<Review, "owner_seq" | "links">>(path + "/people", { method: "PUT", body: JSON.stringify(body) }),
    onSuccess: result => {
      // The import itself (same query) takes the answer at once; the columns reload behind, without holding the
      // controls: waiting for every column of a large side-by-side view froze the owner and person boxes.
      client.setQueryData<Review>([path], current => current && { ...current, ...result });
      void client.invalidateQueries({ queryKey: timelineKeys.all(code) });
    },
  });
  const count = (key: string) => (d?.rows ?? []).filter(r => String(r.sender_seq) === key).length;
  return <PanelSection title="Selected chat">
    <p className="ctl-chat-head"><span className="id">Private</span> {importName(column.title || d?.name || "")}</p>
    {draft.isPending && <Spin />}
    {draft.error && <Alert type="error" title={draft.error.message} />}
    {d && <>
      <div className="ctl-chat-actions">
        <PeopleColours palette={palette} busy={link.isPending} error={link.error}
          ownerHint={fixedOwner ? "Direction comes from the export." : undefined}
          onOwner={fixedOwner ? undefined : key => link.mutate({ sender_seq: key ? Number(key) : null })}
          onLink={(key, party, new_person) => link.mutateAsync({ sender_seq: Number(key), party, new_person })} />
        <RefLink to={reviewMessageUrl(code, id)}>Open private import</RefLink>
      </div>
      <p className="muted chat-small">{plural(d.rows.length, "message")} · {plural(senders.length, "sender")} ·
        {" "}{plural(d.filed.length, "piece")} in evidence · times as written in the export</p>
      {target && <LinkSender palette={palette} senderKey={target} count={count(target)} onClose={() => setTarget(undefined)}
        onSave={(party, new_person) => link.mutateAsync({ sender_seq: Number(target), party, new_person })} />}
    </>}
  </PanelSection>;
}
