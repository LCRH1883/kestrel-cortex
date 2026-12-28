import { ColumnWidthOutlined, CopyOutlined, MessageOutlined, SettingOutlined } from "@caseorg/ui/icons";
import { Alert, App as AntApp, Spin } from "antd";
import { Fragment, useMemo, useRef, type KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatTimelineUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { LIST_ROW_SELECTOR, ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { useChatGroups } from "./api";
import { coverage, PlatformIcon, plural, StatusMark } from "./format";
import type { ChatGroup, ChatSourceSummary } from "./types";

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
    <PanelSection title="In evidence" count={sources.length}>
      {error && <Alert type="error" showIcon title={error} style={{ margin: "0 12px" }} />}
      {loading && <Spin size="small" style={{ display: "block", margin: 16 }} />}
      {!loading && !error && sources.length === 0 && (
        <p className="muted chat-side-pad">No chats in evidence yet.</p>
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
                className="chat-row"
                title={<><PlatformIcon platform={s.platform} /><span className="chat-row-title">{s.title || s.label}</span></>}
                meta={<span className="num">{s.message_count.toLocaleString()}</span>}
                secondary={
                  <span className="chat-row-lines">
                    <span className="num">{coverage(s.coverage_start, s.coverage_end)}</span>
                    <span className="chat-row-last">
                      <span>{s.platform_label}</span>
                      <RefLink className="id" to={evidenceUrl(code, s.label)} title="Open in the evidence register">{s.label}</RefLink>
                    </span>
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
