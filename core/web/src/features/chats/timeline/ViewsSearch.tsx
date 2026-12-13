import { CopyOutlined, DeleteOutlined, EditOutlined, FolderOpenOutlined } from "@ant-design/icons";
import { Alert, App as AntApp, Button, Input, Popconfirm, Spin } from "antd";
import { copyText } from "@caseorg/ui/menus/copy";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { useEffect, useState } from "react";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { plural } from "../format";
import { errorText, useDeleteView, useSaveView, useTimelineSearch, useTimelineViews } from "./api";
import { alsoIn } from "./GridRows";
import { clock, dateLabel } from "./rows";
import type { SearchHit, TimelineView, TimelineViewInput } from "./types";

/** Left panel: saved views (open, save as, rename, delete). */
export function ViewsSection({
  code,
  current,
  settings,
  onOpen,
}: {
  code: string;
  /** The open view's id. */
  current?: number;
  /** What "Save as" stores: the columns and options now on screen. */
  settings: Omit<TimelineViewInput, "title">;
  onOpen: (v: TimelineView) => void;
}) {
  const views = useTimelineViews(code);
  const save = useSaveView(code);
  const remove = useDeleteView(code);
  const [title, setTitle] = useState("");
  const [renaming, setRenaming] = useState<{ id: number; title: string } | null>(null);
  const list = views.data?.views ?? [];
  const { message, modal } = AntApp.useApp();
  const { bind, menu } = useContextMenuAt();
  const viewMenu = (v: TimelineView) =>
    bind(() => [
      { key: "open", label: "Open view", icon: <FolderOpenOutlined />, onSelect: () => onOpen(v) },
      { key: "rename", label: "Rename…", icon: <EditOutlined />, onSelect: () => setRenaming({ id: v.id, title: v.title }) },
      { type: "divider" },
      { key: "copy", label: "Copy name", icon: <CopyOutlined />, onSelect: () => copyText(message, v.title, "Name") },
      { type: "divider" },
      {
        key: "delete",
        label: "Delete view…",
        icon: <DeleteOutlined />,
        danger: true,
        onSelect: () =>
          modal.confirm({
            title: `Delete the view “${v.title}”?`,
            content: "The chats are not changed.",
            okText: "Delete",
            okButtonProps: { danger: true },
            onOk: () => remove.mutateAsync(v.id),
          }),
      },
    ]);

  const saveAs = () =>
    save.mutate({ ...settings, title: title.trim() }, { onSuccess: (v) => (setTitle(""), onOpen(v)) });

  return (
    <PanelSection title="Saved views" count={list.length}>
      {views.isPending && <Spin size="small" style={{ display: "block", margin: 16 }} />}
      {views.isError && <Alert type="error" showIcon title={errorText(views.error)} style={{ margin: "0 12px" }} />}
      {menu}
      <div role="list" aria-label="Saved views">
        {list.map((v) =>
          renaming?.id === v.id ? (
            <div key={v.id} className="ctl-rename" role="listitem">
              <Input
                size="small"
                autoFocus
                aria-label="New name"
                value={renaming.title}
                maxLength={200}
                onChange={(e) => setRenaming({ id: v.id, title: e.target.value })}
                onPressEnter={() =>
                  renaming.title.trim() &&
                  save.mutate({ id: v.id, title: renaming.title.trim() }, { onSuccess: () => setRenaming(null) })
                }
                onKeyDown={(e) => e.key === "Escape" && setRenaming(null)}
              />
              <Button size="small" onClick={() => setRenaming(null)}>
                Cancel
              </Button>
            </div>
          ) : (
            <div key={v.id} role="listitem" className="ctl-view" {...viewMenu(v)}>
              <ListRow
                selected={v.id === current}
                title={v.title}
                onClick={() => onOpen(v)}
                secondary={
                  <span className="chat-source-meta">
                    <span>{plural(v.columns.length, "chat")}</span>
                    {v.hidden_columns > 0 && (
                      <span className="chat-status">
                        <span className="dot m-warn" aria-hidden /> {plural(v.hidden_columns, "chat")} no longer available
                      </span>
                    )}
                  </span>
                }
              />
              <span className="ctl-view-actions">
                <Button size="small" type="text" icon={<EditOutlined />} aria-label={`Rename ${v.title}`} title="Rename" onClick={() => setRenaming({ id: v.id, title: v.title })} />
                <Popconfirm title={`Delete the view “${v.title}”?`} description="The chats are not changed." okText="Delete" onConfirm={() => remove.mutate(v.id)}>
                  <Button size="small" type="text" icon={<DeleteOutlined />} aria-label={`Delete ${v.title}`} title="Delete" />
                </Popconfirm>
              </span>
            </div>
          ),
        )}
      </div>
      <div className="ctl-saveas">
        <Input
          size="small"
          placeholder="Name for these columns and options"
          aria-label="Name of the new saved view"
          value={title}
          maxLength={200}
          onChange={(e) => setTitle(e.target.value)}
          onPressEnter={() => title.trim() && settings.columns.length && saveAs()}
        />
        <Button size="small" disabled={!title.trim() || !settings.columns.length} loading={save.isPending} onClick={saveAs}>
          Save as
        </Button>
      </div>
      {(save.isError || remove.isError) && (
        <Alert type="error" showIcon title={errorText(save.error ?? remove.error)} style={{ margin: "4px 12px" }} />
      )}
    </PanelSection>
  );
}

/** Left panel: words or a sender in any of the shown chats; a hit jumps the timeline there. */
export function SearchSection({
  code,
  sources,
  titles,
  tz,
  selected,
  onHit,
}: {
  code: string;
  sources: string[];
  /** Column titles by col, for the hit lines. */
  titles: string[];
  tz: string;
  selected?: string;
  onHit: (hit: Pick<SearchHit, "id" | "col" | "seq" | "at">) => void;
}) {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const key = sources.join(",");
  useEffect(() => setQ(""), [key]); // other chats: the old hits no longer apply
  const search = useTimelineSearch(code, sources, q);
  const hits = search.data?.hits ?? [];
  const voice = search.data?.transcript_hits ?? [];
  const { message } = AntApp.useApp();
  const { bind, menu } = useContextMenuAt();
  return (
    <PanelSection title="Find in these chats" count={search.data ? search.data.total : undefined}>
      <div className="chat-find ctl-find">
        <Input.Search
          allowClear
          placeholder="Words in a message or a sender"
          aria-label="Search the chats shown"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onSearch={(v) => setQ(v.trim())}
        />
      </div>
      {q && q.length < 2 && <p className="muted chat-side-pad">Type at least two characters.</p>}
      {search.isFetching && <Spin size="small" style={{ display: "block", margin: 12 }} />}
      {search.isError && <Alert type="error" showIcon title={errorText(search.error)} style={{ margin: "0 12px" }} />}
      {search.data && !hits.length && <p className="muted chat-side-pad">No messages match.</p>}
      {voice.length > 0 && (
        <div role="list" aria-label="Voice-note transcripts containing the words" className="ctl-hits">
          <p className="muted chat-side-pad">In {plural(voice.length, "voice-note transcript")} (not message text):</p>
          {voice.map((h) => {
            const ms = Date.parse(h.at);
            return (
              <div role="listitem" key={`t${h.transcript}`}>
                <ListRow
                  selected={h.id === selected}
                  title={h.snippet}
                  onClick={() => onHit(h)}
                  secondary={
                    <span className="chat-source-meta">
                      <span className="num">
                        {dateLabel(ms, tz)} {clock(ms, tz)}
                      </span>
                      <span>in the transcript of {h.name}</span>
                      <span className="muted">{titles[h.col] ?? `Chat ${h.col + 1}`}</span>
                    </span>
                  }
                />
              </div>
            );
          })}
        </div>
      )}
      {search.data && search.data.total > hits.length && (
        <p className="muted chat-side-pad">Showing the first {hits.length} of {search.data.total.toLocaleString()}.</p>
      )}
      {menu}
      <div role="list" aria-label="Search results" className="ctl-hits">
        {hits.map((h) => {
          const ms = Date.parse(h.at);
          return (
            <div
              role="listitem"
              key={h.id}
              {...bind(() => [
                { key: "go", label: "Show in the timeline", icon: <FolderOpenOutlined />, onSelect: () => onHit(h) },
                { type: "divider" },
                {
                  key: "copy",
                  label: "Copy message",
                  icon: <CopyOutlined />,
                  onSelect: () =>
                    copyText(message, `${dateLabel(ms, tz)} ${clock(ms, tz)} ${h.sender}: ${h.body}`, "Message"),
                },
              ])}
            >
              <ListRow
                selected={h.id === selected}
                title={h.body || h.sender || "(no text)"}
                onClick={() => onHit(h)}
                secondary={
                  <span className="chat-source-meta">
                    <span className="num">
                      {dateLabel(ms, tz)} {clock(ms, tz)}
                    </span>
                    <span>{h.name || h.sender}</span>
                    <span className="muted">{titles[h.col] ?? `Chat ${h.col + 1}`}</span>
                    {h.conflict && <strong>Conflicting Teams ID</strong>}
                    {h.duplicate_of && <span className="muted">{alsoIn(h.duplicate_of, titles)}</span>}
                  </span>
                }
              />
            </div>
          );
        })}
      </div>
    </PanelSection>
  );
}
