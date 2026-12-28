import { CopyOutlined, FolderOpenOutlined } from "@caseorg/ui/icons";
import { Alert, App as AntApp, Spin } from "antd";
import { copyText } from "@caseorg/ui/menus/copy";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { plural } from "../format";
import { errorText, useTimelineSearch } from "./api";
import { alsoIn } from "./GridRows";
import { clock, dateLabel } from "./rows";
import type { SearchHit } from "./types";

/** Right panel, Results tab: words or a sender in any of the shown chats; a hit jumps the timeline there. */
export function SearchResults({
  code,
  sources,
  q,
  titles,
  tz,
  selected,
  onHit,
}: {
  code: string;
  sources: string[];
  q: string;
  /** Column titles by col, for the hit lines. */
  titles: string[];
  tz: string;
  selected?: string;
  onHit: (hit: Pick<SearchHit, "id" | "col" | "seq" | "at">) => void;
}) {
  const search = useTimelineSearch(code, sources, q);
  const hits = search.data?.hits ?? [];
  const voice = search.data?.transcript_hits ?? [];
  const { message } = AntApp.useApp();
  const { bind, menu } = useContextMenuAt();
  return (
    <PanelSection title={`“${q}”`} count={search.data ? search.data.total : undefined}>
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
