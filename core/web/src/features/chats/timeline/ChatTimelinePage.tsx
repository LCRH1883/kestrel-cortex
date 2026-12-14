import { Button, Input } from "antd";
import { useCallback, useMemo, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatsUrl } from "@caseorg/ui/links/urls";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { useChatSources } from "../api";
import { plural } from "../format";
import { useDensity } from "./api";
import { DensityStrip } from "./DensityStrip";
import { ExcerptsSection, useTimeSlice } from "./excerpts";
import { formatLayerChoice, layersParam, parseLayerChoice, withLayer } from "./layerChoice";
import { ChatPicker, MAX_COLUMNS, OptionsSection } from "./LeftPanel";
import { validZone, zonedToUtc } from "./rows";
import { TimelineSide } from "./SidePanel";
import { TimelineGrid, type Jump } from "./TimelineGrid";
import type { Grouping, TimelineColumn, TimelineMessage } from "./types";
import { useTimelineNotes } from "./useTimelineNotes";
import { SearchSection, ViewsSection } from "./ViewsSearch";
import "../chats.css";
import "./timeline.css";

const GROUPINGS: Grouping[] = ["minute", "strict", "hour", "day"];
const browserZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

/**
 * Several chats side by side in one scroll (shared rows, like a side-by-side diff). All state is
 * in the URL: /c/:code/chats/timeline?sources=&at=&msg=&group=&gap=&tz=&view=&tl=, so Back/Forward,
 * links and search hits work. ?tl= is the translation layer shown per chat (layerChoice.ts).
 */
export function ChatTimelinePage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const sources = useMemo(
    () => [...new Set((params.get("sources") ?? "").split(",").map((s) => s.trim()).filter(Boolean))].slice(0, MAX_COLUMNS),
    [params],
  );
  const at = params.get("at") ?? undefined;
  const msg = params.get("msg") ?? undefined;
  const groupParam = params.get("group") as Grouping | null;
  const grouping: Grouping = groupParam && GROUPINGS.includes(groupParam) ? groupParam : "minute";
  const gapParam = Number(params.get("gap"));
  const gapMinutes = Number.isInteger(gapParam) && gapParam >= 10 && gapParam <= 43200 ? gapParam : 360;
  const tzParam = params.get("tz") ?? "";
  const tzSetting = validZone(tzParam) ? tzParam : "";
  const zone = tzSetting || browserZone();
  const viewId = Number(params.get("view")) || undefined;
  const tlParam = params.get("tl");
  const layerChoice = useMemo(() => parseLayerChoice(tlParam, sources), [tlParam, sources]);
  const layers = layersParam(layerChoice, sources);

  const setQuery = useCallback(
    (patch: Record<string, string | number | null | undefined>, replace = false) =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const [k, v] of Object.entries(patch)) {
            if (v == null || v === "") next.delete(k);
            else next.set(k, String(v));
          }
          return next;
        },
        { replace },
      ),
    [setParams],
  );

  // A jump: every change of ?at= / ?msg= (also Back/Forward), plus repeats of the same target.
  // Derived during render so a grid remounted in the same update already sees the new target.
  const [jump, setJump] = useState<Jump>({ at, msg, n: 0 });
  if (jump.at !== at || jump.msg !== msg) setJump({ at, msg, n: jump.n + 1 });
  const goTo = useCallback(
    (target: { at?: string; msg?: string }) => {
      // Same target again (scrolled away since): the URL does not change, so ask again directly.
      if (target.at === at && target.msg === msg) setJump((j) => ({ ...j, n: j.n + 1 }));
      else setQuery({ at: target.at ?? null, msg: target.msg ?? null });
    },
    [setQuery, at, msg],
  );

  const list = useChatSources(code);
  const density = useDensity(code, sources, zone);
  const gridKey = JSON.stringify([code, sources]);
  const [loaded, setLoaded] = useState<{ key: string; columns: TimelineColumn[]; message?: TimelineMessage }>();
  const onLoaded = useCallback((columns: TimelineColumn[], message?: TimelineMessage) =>
    setLoaded({ key: gridKey, columns, message }), [gridKey]);
  const [topDay, setTopDay] = useState<string>();
  const current = loaded?.key === gridKey ? loaded : undefined;
  const columns = current?.columns ?? [];
  const selectedMessage = current?.message?.id === msg ? current?.message : undefined;
  const column = selectedMessage ? columns[selectedMessage.col] : undefined;

  const onSelect = useCallback((m: TimelineMessage) => setQuery({ msg: m.id, at: null }, true), [setQuery]);
  const notes = useTimelineNotes({ code, sources, columns, tz: zone, selected: msg, onSelect });
  const slice = useTimeSlice({ code, sources, columns, tz: zone, messagesRef: notes.messagesRef });
  const extras = useMemo(
    () => ({
      ...notes.extras,
      sliced: slice.sliced,
      menu: (m: TimelineMessage) => [...notes.extras.menu(m), { type: "divider" as const }, ...slice.menu(m)],
    }),
    [notes.extras, slice.sliced, slice.menu],
  );
  // Other columns: message ids ("<col>:<seq>") and the open view no longer apply.
  const setSources = (labels: string[]) => {
    slice.setSlice(null);
    setQuery({ sources: labels.join(","), msg: null, view: null });
  };

  const [date, setDate] = useState("");
  const dateMs = date ? zonedToUtc(date, zone) : null;
  const starts = columns.map((c) => c.coverage_start).filter(Boolean) as string[];
  const ends = columns.map((c) => c.coverage_end).filter(Boolean) as string[];
  const firstAt = starts.sort()[0];
  const lastAt = ends.sort()[ends.length - 1];
  const onLayer = useCallback(
    (label: string, layer: number | null) => setQuery({ tl: formatLayerChoice(withLayer(layerChoice, label, layer), sources) }, true),
    [setQuery, layerChoice, sources],
  );

  return (
    <Workspace
      id="chat-timeline"
      reveal={{ right: msg }}
      left={{
        label: "Chats and options",
        title: "Side by side",
        content: (
          <>
            <ChatPicker
              sources={list.data?.sources ?? []}
              loading={list.isPending}
              error={list.error?.message}
              chosen={sources}
              onChange={setSources}
            />
            <OptionsSection
              grouping={grouping}
              gapMinutes={gapMinutes}
              tz={tzSetting}
              browserZone={browserZone()}
              onChange={(p) => setQuery(p, true)}
            />
            <ViewsSection
              code={code}
              current={viewId}
              settings={{
                columns: sources,
                grouping,
                gap_minutes: gapMinutes,
                display_tz: tzSetting,
                translations: layerChoice,
              }}
              onOpen={(v) =>
                setQuery({
                  sources: v.columns.join(","),
                  group: v.grouping,
                  gap: v.gap_minutes,
                  tz: v.display_tz,
                  tl: formatLayerChoice(v.translations ?? {}, v.columns),
                  view: v.id,
                  msg: null,
                  at: null,
                })
              }
            />
            <ExcerptsSection
              code={code}
              tz={zone}
              layers={layerChoice}
              onOpen={(e) => {
                setQuery({ sources: e.parts.map((p) => p.label).join(","), at: e.start_at, msg: null, view: null });
                slice.compareCurrent(e);
              }}
            />
            {sources.length > 0 && (
              <SearchSection
                code={code}
                sources={sources}
                titles={columns.map((c) => c.title || c.label)}
                tz={zone}
                selected={msg}
                onHit={(h) => goTo({ msg: h.id })}
              />
            )}
          </>
        ),
      }}
      right={{
        label: "Message details",
        title: "Message",
        content: (
          <TimelineSide
            code={code}
            message={selectedMessage}
            column={column}
            tz={zone}
            selected={msg}
            notes={notes.notesFor}
            originalSignal={notes.original}
          />
        ),
      }}
    >
      <Toolbar>
        <h1 className="chat-title">Chats side by side</h1>
        <span className="muted chat-small">{plural(sources.length, "chat")}</span>
        <span className="ctl-jump">
          <Input
            size="small"
            type="datetime-local"
            aria-label={`Date and time to go to, in ${zone}`}
            value={date}
            onChange={(e) => setDate(e.target.value)}
            onPressEnter={() => dateMs != null && goTo({ at: new Date(dateMs).toISOString() })}
            style={{ width: 200 }}
          />
          <Button size="small" disabled={dateMs == null} onClick={() => dateMs != null && goTo({ at: new Date(dateMs).toISOString() })}>
            Go to date
          </Button>
          <Button size="small" disabled={!firstAt} onClick={() => firstAt && goTo({ at: firstAt })}>
            First
          </Button>
          <Button size="small" disabled={!lastAt} onClick={() => lastAt && goTo({ at: lastAt })}>
            Last
          </Button>
        </span>
        {slice.keepButton}
        <RefLink to={chatsUrl(code)} title="One chat at a time">
          Single chat
        </RefLink>
      </Toolbar>
      {!sources.length ? (
        <p className="muted chat-pad">Choose chats on the left to see them side by side in time order.</p>
      ) : (
        <>
          {notes.rangeBar}
          {slice.bar}
          <div className="ctl-body">
            <TimelineGrid
              key={gridKey}
              code={code}
              sources={sources}
              grouping={grouping}
              gapMinutes={gapMinutes}
              tz={zone}
              jump={jump}
              selected={msg}
              onSelect={onSelect}
              onLoaded={onLoaded}
              onTopDay={setTopDay}
              extras={extras}
              onExtend={notes.extend}
              messagesRef={notes.messagesRef}
              layers={layers}
              onLayer={onLayer}
              onSlice={slice.setSlice}
            />
            <DensityStrip
              data={density.data}
              lanes={sources.length}
              currentDay={topDay}
              onDay={(day) => {
                const ms = zonedToUtc(day, zone);
                if (ms != null) goTo({ at: new Date(ms).toISOString() });
              }}
            />
          </div>
          {notes.dialogs}
          {slice.dialog}
        </>
      )}
    </Workspace>
  );
}
