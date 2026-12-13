import { ColumnWidthOutlined, CopyOutlined, MessageOutlined, SettingOutlined } from "@ant-design/icons";
import { Alert, App as AntApp, Button, Input, Select, Spin } from "antd";
import { Fragment, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatCompareUrl, chatTimelineUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { LIST_ROW_SELECTOR, ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { useChatGroups } from "./api";
import { coverage, PlatformMark, plural, StatusMark } from "./format";
import { GroupsModal } from "./groups/GroupsModal";
import { MentionsModal } from "./mentions/MentionsModal";
import type { ChatGroup, ChatSourceSummary, Participant } from "./types";

/** Display order: each saved group's chats under its name, then the rest. ``heads`` maps a row to its heading. */
function arrange(sources: ChatSourceSummary[], groups: ChatGroup[] = []) {
  const ordered: ChatSourceSummary[] = [];
  const heads = new Map<number, { name: string; count?: number }>();
  const placed = new Set<string>();
  for (const g of groups) {
    const chats = sources.filter((s) => !placed.has(s.label) && g.chats.some((c) => c.label === s.label));
    if (!chats.length) continue;
    heads.set(ordered.length, { name: g.label, count: chats.length });
    chats.forEach((s) => placed.add(s.label));
    ordered.push(...chats);
  }
  const rest = sources.filter((s) => !placed.has(s.label));
  if (ordered.length && rest.length) heads.set(ordered.length, { name: "Other chats" });
  return { ordered: [...ordered, ...rest], heads };
}

/** Left panel: the chat exports in this proceeding. */
export function SourceList({
  code,
  sources: listed,
  loading,
  error,
  selected,
  onSelect,
  onSettings,
}: {
  code: string;
  sources: ChatSourceSummary[];
  loading: boolean;
  error?: string;
  selected?: string;
  onSelect: (s: ChatSourceSummary) => void;
  /** Open the chat with its Settings tab showing. */
  onSettings: (s: ChatSourceSummary) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const { message } = AntApp.useApp();
  const { bind, menu } = useContextMenuAt();
  const saved = useChatGroups(code).data?.groups;
  const { ordered: sources, heads } = useMemo(() => arrange(listed, saved), [listed, saved]);
  const [finding, setFinding] = useState(false);
  const [naming, setNaming] = useState(false);
  const readable = (s: ChatSourceSummary) => s.status === "ready" || s.status === "needs_review";
  const anchor = (sources.find((s) => s.label === selected && readable(s)) ?? sources.find(readable))?.label;
  const menuFor = (s: ChatSourceSummary) => [
    { key: "open", label: "Open", icon: <MessageOutlined />, onSelect: () => onSelect(s) },
    {
      key: "side",
      label: "Open side by side",
      icon: <ColumnWidthOutlined />,
      disabled: s.status !== "ready",
      reason: `This chat is ${s.status_label.toLowerCase()}, not ready`,
      onSelect: () => navigate(chatTimelineUrl(code, { sources: [s.label] })),
    },
    { key: "settings", label: "Open settings", icon: <SettingOutlined />, onSelect: () => onSettings(s) },
    { type: "divider" as const },
    {
      key: "copy",
      label: "Copy label",
      icon: <CopyOutlined />,
      onSelect: () =>
        navigator.clipboard.writeText(s.label).then(
          () => message.success("Label copied"),
          () => message.error("Could not copy the label"),
        ),
    },
  ];
  const index = sources.findIndex((s) => s.label === selected);

  function onKeyDown(e: KeyboardEvent) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    if (!sources.length) return;
    const next = index < 0 ? 0 : Math.min(sources.length - 1, Math.max(0, index + (e.key === "ArrowDown" ? 1 : -1)));
    onSelect(sources[next]);
    ref.current?.querySelectorAll<HTMLElement>(LIST_ROW_SELECTOR)[next]?.focus();
  }

  return (
    <PanelSection title="Chats" count={sources.length}>
      {sources.length > 0 && (
        <div role="group" aria-label="Chat tools" className="chat-source-actions">
          <Button type="link" size="small" onClick={() => setNaming(true)} title="People of the case named in messages">
            Names…
          </Button>
          {sources.length > 1 && (
            <Button
              type="link"
              size="small"
              title="Your export and their copy of one conversation, message by message"
              onClick={() => navigate(chatCompareUrl(code, { a: selected ?? null }))}
            >
              Compare…
            </Button>
          )}
          {sources.length > 1 && (
            <Button
              type="link"
              size="small"
              onClick={() => setFinding(true)}
              title="Find chats that are the same conversation"
            >
              Find copies and parts…
            </Button>
          )}
        </div>
      )}
      {finding && <GroupsModal code={code} anchor={anchor} onClose={() => setFinding(false)} />}
      {naming && <MentionsModal code={code} onClose={() => setNaming(false)} />}
      {error && <Alert type="error" showIcon title={error} style={{ margin: "0 12px" }} />}
      {loading && <Spin size="small" style={{ display: "block", margin: 16 }} />}
      {!loading && !error && sources.length === 0 && (
        <p className="muted chat-side-pad">No chats in {code} yet. Use Import → Chat export at the top to add one.</p>
      )}
      <div ref={ref} className="chat-sources" role="list" aria-label="Chats, ↑↓ to move" onKeyDown={onKeyDown}>
        {menu}
        {sources.map((s, i) => (
          <Fragment key={`${s.label}:${s.version}`}>
            {heads.has(i) && (
              <div role="listitem" className="chat-group-head">
                <span className="chat-group-name">{heads.get(i)!.name}</span>
                {heads.get(i)!.count != null && (
                  <span className="muted"> · same conversation, {plural(heads.get(i)!.count!, "chat")}</span>
                )}
              </div>
            )}
            <div role="listitem" {...bind(() => menuFor(s))}>
              <ListRow
                withLinks
                selected={s.label === selected}
                tabIndex={i === (index < 0 ? 0 : index) ? 0 : -1}
                onClick={() => onSelect(s)}
                aria-label={`${s.title}, ${s.platform_label}, ${plural(s.message_count, "message")}, ${s.status_label}`}
                title={s.title || s.label}
                trailing={
                  <RefLink to={evidenceUrl(code, s.label)} title="Open in the evidence register">
                    <span className="id">{s.label}</span>
                  </RefLink>
                }
                secondary={
                  <span className="chat-source-meta">
                    <PlatformMark platform={s.platform} label={s.platform_label} />
                    <span className="num">{plural(s.message_count, "message")}</span>
                    <span className="num">{coverage(s.coverage_start, s.coverage_end)}</span>
                    {s.status !== "ready" && <StatusMark status={s.status} label={s.status_label} />}
                    {!s.timezone_confirmed && s.status !== "pending" && (
                      <span className="chat-status" title={`Times read as ${s.timezone}; not confirmed`}>
                        <span className="dot m-warn" aria-hidden /> timezone assumed
                      </span>
                    )}
                  </span>
                }
              />
            </div>
          </Fragment>
        ))}
      </div>
    </PanelSection>
  );
}

/** Left panel: search and sender filter for the open chat (applied in the centre). */
export function FindSection({
  q,
  sender,
  language = "",
  languages = [],
  participants,
  onChange,
  children,
}: {
  q: string;
  sender: string;
  /** The language filter in force and its choices (none when no language was detected in this chat). */
  language?: string;
  languages?: { value: string; label: string }[];
  participants: Participant[];
  onChange: (next: { q?: string; sender?: string; lang?: string }) => void;
  /** Hits that are not messages (words in voice-note transcripts), for the words last searched. */
  children?: (searched: string) => ReactNode;
}) {
  const [text, setText] = useState(q);
  // The words last searched for: kept when a transcript hit clears the message filter to jump to its message.
  const [searched, setSearched] = useState(q);
  useEffect(() => {
    setText(q); // Back/Forward changes ?q=
    if (q) setSearched(q);
  }, [q]);
  const active = !!(q || sender || language);
  return (
    <PanelSection
      title="Find in this chat"
      extra={
        active ? (
          <Button
            type="link"
            size="small"
            onClick={() => {
              setSearched("");
              onChange({ q: "", sender: "", lang: "" });
            }}
          >
            Clear
          </Button>
        ) : undefined
      }
    >
      <div className="chat-find">
        <Input.Search
          allowClear
          placeholder="Words in a message or a sender"
          aria-label="Search this chat"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onSearch={(v) => {
            setSearched(v.trim());
            onChange({ q: v.trim() });
          }}
        />
        <label htmlFor="chat-sender">Sender</label>
        <Select
          id="chat-sender"
          showSearch
          value={sender}
          onChange={(v) => onChange({ sender: v })}
          options={[
            { value: "", label: "Everyone" },
            ...participants.map((p) => ({
              value: p.name,
              label: `${p.name}${p.is_self ? " (owner)" : ""} · ${p.message_count.toLocaleString()}`,
            })),
          ]}
        />
        {languages.length > 0 && (
          <>
            <label htmlFor="chat-language">Language</label>
            <Select id="chat-language" value={language} onChange={(v) => onChange({ lang: v })} options={languages} />
          </>
        )}
      </div>
      {searched && children?.(searched)}
    </PanelSection>
  );
}
