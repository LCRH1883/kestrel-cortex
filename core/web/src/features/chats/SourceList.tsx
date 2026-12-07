import { ColumnWidthOutlined, CopyOutlined, MessageOutlined, SettingOutlined } from "@ant-design/icons";
import { Alert, App as AntApp, Button, Input, Select, Spin } from "antd";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatTimelineUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { LIST_ROW_SELECTOR, ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { coverage, PlatformMark, plural, StatusMark } from "./format";
import type { ChatSourceSummary, Participant } from "./types";

/** Left panel: the chat exports in this proceeding. */
export function SourceList({
  code,
  sources,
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
      {error && <Alert type="error" showIcon title={error} style={{ margin: "0 12px" }} />}
      {loading && <Spin size="small" style={{ display: "block", margin: 16 }} />}
      {!loading && !error && sources.length === 0 && (
        <p className="muted chat-side-pad">No chats in {code} yet. Use Import → Chat export at the top to add one.</p>
      )}
      <div ref={ref} className="chat-sources" role="list" aria-label="Chats, ↑↓ to move" onKeyDown={onKeyDown}>
        {menu}
        {sources.map((s, i) => (
          <div role="listitem" key={`${s.label}:${s.version}`} {...bind(() => menuFor(s))}>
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
        ))}
      </div>
    </PanelSection>
  );
}

/** Left panel: search and sender filter for the open chat (applied in the centre). */
export function FindSection({
  q,
  sender,
  participants,
  onChange,
}: {
  q: string;
  sender: string;
  participants: Participant[];
  onChange: (next: { q?: string; sender?: string }) => void;
}) {
  const [text, setText] = useState(q);
  useEffect(() => setText(q), [q]); // Back/Forward changes ?q=
  const active = !!(q || sender);
  return (
    <PanelSection
      title="Find in this chat"
      extra={
        active ? (
          <Button type="link" size="small" onClick={() => onChange({ q: "", sender: "" })}>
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
          onSearch={(v) => onChange({ q: v.trim() })}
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
      </div>
    </PanelSection>
  );
}
