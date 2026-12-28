import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { EyeInvisibleOutlined, EyeOutlined, FileDoneOutlined, LockOutlined, PlusOutlined, ScissorOutlined, StopOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Modal, Select, Spin, Switch } from "antd";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { chatKeys } from "./api";
import { localMinute, plural } from "./format";
import { importName, reviewsPath } from "./privateColumns";
import { MODE_WORDS, useScopeChange, useScopeEditor, whenIn, windowSpan, type ScopeMode } from "./scope/ScopeWindows";
import "./chatIndex.css";

/**
 * One line of the chat timeline list: a Confidential / Ignored section, chat text filed as evidence, a case scope
 * window (Included / Excluded time across every chat), or a "not for court" mark on a filed chat.
 */
export interface IndexEntry {
  kind: "confidential" | "ignore" | "evidence" | "scope" | "court";
  key: string;
  id: number;
  /** The private import; null for scope windows and filed chats' marks. */
  review: number | null;
  /** Filed chats' marks: the chat's evidence label. */
  source?: string;
  chat: string;
  label: string;
  name?: string;
  evidence?: string;
  flagged?: boolean;
  count: number;
  /** Times as written in the export (shown as UTC); real instants for scope windows and filed chats' marks. */
  start: string | null;
  end: string | null;
  /** First message with a time (else the first message). */
  msg: number | null;
  ranges: [number, number][];
  /** Scope windows only. */
  mode?: ScopeMode;
  enabled?: boolean;
}

export const chatIndexKey = (code: string) => [...chatKeys.all(code), "index"] as const;

export function useChatIndex(code: string) {
  return useQuery({
    queryKey: chatIndexKey(code),
    queryFn: () => api<{ entries: IndexEntry[] }>(`proceedings/${code}/chats/index`),
  });
}

/** After a section changes: the list, the import and every side-by-side window. */
export function refreshAfterSections(client: ReturnType<typeof useQueryClient>, code: string) {
  return Promise.all([
    client.invalidateQueries({ queryKey: chatKeys.all(code) }),
    client.invalidateQueries({ queryKey: [reviewsPath(code)] }),
    client.invalidateQueries({ predicate: q => typeof q.queryKey[0] === "string" && q.queryKey[0].startsWith(reviewsPath(code) + "/") }),
  ]);
}

const WORDS = { confidential: "Confidential", ignore: "Ignored", evidence: "In evidence", scope: "Case scope",
  court: "Not for court" } as const;
const ICONS = { confidential: <LockOutlined />, ignore: <EyeInvisibleOutlined />, evidence: <FileDoneOutlined />,
  scope: <ScissorOutlined />, court: <StopOutlined /> };
export type IndexFilter = "all" | IndexEntry["kind"];

const when = (iso: string | null) => localMinute(iso) ?? "No readable time";

function span(e: IndexEntry) {
  if (!e.start) return when(null);
  if (!e.end || e.end === e.start) return when(e.start);
  const sameDay = e.start.slice(0, 10) === e.end.slice(0, 10);
  return `${when(e.start)} – ${sameDay ? e.end.slice(11, 16) : when(e.end)}`;
}

/** A filed chat's mark: real instants, shown in the view's zone. */
function courtSpan(e: IndexEntry, tz: string) {
  if (!e.start) return when(null);
  return !e.end || e.end === e.start ? whenIn(e.start, tz) : `${whenIn(e.start, tz)} – ${whenIn(e.end, tz)}`;
}

/**
 * The chat timeline list: every Confidential / Ignored section and every piece of a private import filed as evidence,
 * in time order, across your private imports in this case. Click one to go to it; right-click to rename or restore a
 * section, or open the evidence.
 */
export function ChatIndex({ code, current = [], onGo, opened, onToggle, tz = "UTC", onGoTime, show }: {
  code: string;
  /** What the list opens on; without it, what it last showed. */
  show?: IndexFilter;
  /** Zone for the times of scope windows (shown and typed). */
  tz?: string;
  /** Go to an instant (a scope window's start or end) in the view; without it, a window opens to be changed. */
  onGoTime?: (iso: string) => void;
  /** The imports being shown, marked in the list. */
  current?: readonly number[];
  onGo: (e: IndexEntry) => void;
  /** Sections shown message by message in the view (the rest are folded into one bar). */
  opened?: ReadonlySet<number>;
  /** Show or fold a section of an import that is in the view. */
  onToggle?: (e: IndexEntry, open: boolean) => void;
}) {
  const index = useChatIndex(code);
  const navigate = useNavigate();
  const client = useQueryClient();
  const [kept, keep] = useListSetting<IndexFilter>("ChatIndex:filter", "all");
  const [opening, setOpening] = useState(show);
  const filter = opening ?? kept;
  const setFilter = (next: IndexFilter) => { setOpening(undefined); keep(next); };
  const [renaming, setRenaming] = useState<IndexEntry>();
  const [name, setName] = useState("");
  const [find, setFind] = useListSetting("ChatIndex:find", "");
  const entries = useMemo(() => index.data?.entries ?? [], [index.data]);
  const [editScope, scopeEditor] = useScopeEditor(code, tz);
  const scopeChange = useScopeChange(code);
  const counts = useMemo(() => {
    const c = { confidential: 0, ignore: 0, evidence: 0, scope: 0, court: 0 };
    for (const e of entries) c[e.kind] += 1;
    return c;
  }, [entries]);
  const needle = find.trim().toLowerCase();
  const shown = entries.filter(e => (filter === "all" || e.kind === filter) && (!needle
    || [e.name, e.label, e.evidence, e.chat && importName(e.chat), WORDS[e.kind], e.mode && MODE_WORDS[e.mode]].some(t => t?.toLowerCase().includes(needle))));
  const isCurrent = (e: IndexEntry) => e.review != null && current.includes(e.review);
  const toggles = (e: IndexEntry) => !!onToggle && (e.kind === "confidential" || e.kind === "ignore") && isCurrent(e);
  const sectionUrl = (e: IndexEntry) => e.kind === "court"
    ? `proceedings/${code}/chats/${encodeURIComponent(e.source ?? "")}/marks/${e.id}`
    : `${reviewsPath(code)}/${e.review}/sections/${e.id}`;
  const rename = useMutation({
    mutationFn: ({ e, name }: { e: IndexEntry; name: string }) =>
      api(sectionUrl(e), { method: "PATCH", body: JSON.stringify({ name }) }),
    onSuccess: async () => { setRenaming(undefined); await refreshAfterSections(client, code); },
  });
  const restore = useMutation({
    mutationFn: (e: IndexEntry) => api(sectionUrl(e), { method: "DELETE" }),
    onSuccess: () => refreshAfterSections(client, code),
  });
  const scopeDraft = (e: IndexEntry) => ({ id: e.id, name: e.name ?? "", mode: e.mode ?? "exclude", start: e.start,
    end: e.end, enabled: e.enabled });
  const goScope = (e: IndexEntry) => {
    const at = e.start ?? e.end;
    if (onGoTime && at) onGoTime(at);
    else editScope(scopeDraft(e));
  };
  return (
    <PanelSection title="Marked sections and dates" count={entries.length}>
      <div className="chat-index">
        <Select size="small" aria-label="Show in the list" value={filter} onChange={setFilter} options={[
          { value: "all", label: `Everything (${entries.length})` },
          { value: "confidential", label: `Confidential (${counts.confidential})` },
          { value: "ignore", label: `Ignored (${counts.ignore})` },
          { value: "evidence", label: `In evidence (${counts.evidence})` },
          { value: "scope", label: `Dates to include (${counts.scope})` },
          { value: "court", label: `Not for court, filed chats (${counts.court})` },
        ]} />
        <Button size="small" icon={<PlusOutlined />} onClick={() => editScope({ mode: "exclude" })}>
          Add a scope window…
        </Button>
        {entries.length > 5 && <Input.Search size="small" allowClear aria-label="Find in the list" placeholder="Find a name, chat or exhibit"
          value={find} onChange={ev => setFind(ev.target.value)} />}
        {index.isPending && <Spin size="small" />}
        {index.error && <Alert type="error" title={index.error.message} />}
        {(rename.error || restore.error || scopeChange.error) &&
          <Alert type="error" title={(rename.error ?? restore.error ?? scopeChange.error)!.message} />}
        {!index.isPending && !shown.length && <p className="muted chat-small">
          {filter === "all" ? "Nothing yet. Right-click messages in a private import to mark them Confidential or Ignored, or add them to evidence."
            : needle ? "Nothing in the list matches." : `No ${WORDS[filter].toLowerCase()} entries.`}</p>}
        <ol className="chat-index-list" aria-label="Marked sections, in time order">
          {shown.map(e => (
            <li key={e.key} data-kind={e.kind} data-current={isCurrent(e) || undefined}>
              <ContextMenu label={`Actions for ${e.label || WORDS[e.kind]}`} items={() => e.kind === "scope" ? [
                ...(onGoTime && (e.start || e.end) ? [{ key: "start", label: e.start ? "Go to its start" : "Go to its end",
                  onSelect: () => goScope(e) }] : []),
                { key: "edit", label: "Change…", onSelect: () => editScope(scopeDraft(e)) },
                { key: "switch", label: e.enabled ? "Switch off" : "Switch on",
                  onSelect: () => scopeChange.mutate({ id: e.id, body: { enabled: !e.enabled } }) },
                { type: "divider" as const },
                { key: "remove", label: "Remove…", danger: true, onSelect: () => Modal.confirm({
                  title: `Remove ${e.name || "this scope window"}?`,
                  content: "Its messages come back into the timeline, search and AI. The log keeps the change.",
                  okText: "Remove", onOk: () => scopeChange.mutateAsync({ id: e.id, body: null }),
                }) },
              ] : e.kind === "court" ? [
                { key: "go", label: "Go to messages", onSelect: () => onGo(e) },
                { key: "rename", label: "Rename…", onSelect: () => { setName(e.name ?? ""); setRenaming(e); } },
              ] : e.kind === "evidence" ? [
                { key: "go", label: "Go to messages", onSelect: () => onGo(e) },
                { key: "open", label: `Open ${e.evidence}`, onSelect: () => navigate(evidenceUrl(code, e.evidence!)) },
              ] : [
                { key: "go", label: "Go to section", onSelect: () => onGo(e) },
                ...(toggles(e) ? [{ key: "toggle", label: opened?.has(e.id) ? "Fold into one bar" : "Show the messages",
                  onSelect: () => onToggle!(e, !opened?.has(e.id)) }] : []),
                { key: "rename", label: "Rename…", onSelect: () => { setName(e.name ?? ""); setRenaming(e); } },
                { type: "divider" as const },
                { key: "restore", label: "Restore to conversation", danger: true, disabled: restore.isPending,
                  onSelect: () => Modal.confirm({
                    title: `Restore ${e.label}?`,
                    content: `${plural(e.count, "message")} go back into the conversation, search and AI. The log keeps this change.`,
                    okText: "Restore", onOk: () => restore.mutateAsync(e),
                  }) },
              ]}>
                {e.kind === "scope" ? (
                <button type="button" className="chat-index-go" onClick={() => goScope(e)}>
                  <span className="chat-index-kind">{ICONS.scope} {MODE_WORDS[e.mode ?? "exclude"]}{e.enabled ? "" : " · off"}</span>
                  <span className="chat-index-label">{e.name || <span className="muted">Unnamed window</span>}</span>
                  <span className="muted chat-small">{windowSpan(e, tz)}</span>
                  <span className="muted chat-small">Every chat in this case</span>
                </button>
                ) : (
                <button type="button" className="chat-index-go" onClick={() => onGo(e)}>
                  <span className="chat-index-kind">{ICONS[e.kind]} {WORDS[e.kind]}</span>
                  <span className="chat-index-label">{e.kind === "evidence" ? <>{e.evidence} · {e.label}</>
                    : e.name || <span className="muted">{e.kind === "court" ? e.label : "Unnamed section"}</span>}</span>
                  <span className="muted chat-small">{e.kind === "court" ? courtSpan(e, tz) : span(e)} · {plural(e.count, "message")}</span>
                  <span className="muted chat-small chat-index-chat">{e.kind === "court" ? `${e.source} · ${e.chat}` : importName(e.chat)}
                    {e.flagged ? " · not for court" : ""}</span>
                </button>
                )}
              </ContextMenu>
              {e.kind === "scope" && (
                <label className="chat-index-toggle chat-small">
                  <Switch size="small" checked={!!e.enabled} loading={scopeChange.isPending && scopeChange.variables?.id === e.id}
                    aria-label={`${e.name || "Scope window"} ${e.enabled ? "on" : "off"}`}
                    onChange={(on) => scopeChange.mutate({ id: e.id, body: { enabled: on } })} />{" "}
                  {e.enabled ? "On" : "Off"}
                </label>
              )}
              {toggles(e) && (() => {
                const open = !!opened?.has(e.id);
                return <Button className="chat-index-toggle chat-small" size="small" type="link"
                  icon={open ? <EyeOutlined /> : <EyeInvisibleOutlined />} aria-pressed={open}
                  aria-label={`${open ? "Fold" : "Show"} ${e.name || e.label}`}
                  onClick={() => onToggle!(e, !open)}>{open ? "Shown · fold into one bar" : "Folded · show the messages"}</Button>;
              })()}
              {e.kind === "evidence" && e.evidence && <RefLink className="chat-small" to={evidenceUrl(code, e.evidence)}>Open {e.evidence}</RefLink>}
            </li>
          ))}
        </ol>
      </div>
      {scopeEditor}
      {renaming && <Modal open title={renaming.kind === "court" ? "Rename not-for-court mark" : "Rename section"} okText="Save" confirmLoading={rename.isPending}
        onCancel={() => setRenaming(undefined)} onOk={() => rename.mutate({ e: renaming, name })}>
        <Input autoFocus maxLength={200} value={name} placeholder={renaming.label}
          onChange={ev => setName(ev.target.value)} onPressEnter={() => rename.mutate({ e: renaming, name })} />
        <p className="muted chat-small">{renaming.kind === "court" ? "Leave empty to name it by its messages. The chat's log keeps the change."
          : "Leave empty to name it by its status and dates."}</p>
      </Modal>}
    </PanelSection>
  );
}
