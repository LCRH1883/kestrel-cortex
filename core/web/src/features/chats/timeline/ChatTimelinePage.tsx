import { ColumnWidthOutlined, FileDoneOutlined, FlagOutlined, VerticalAlignBottomOutlined, VerticalAlignTopOutlined } from "@caseorg/ui/icons";
import { useCallback, useMemo, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import { useChatSources } from "../api";
import { paletteStyles, type Person } from "../PeopleColours";
import "../peopleColours.css";
import { ChatViewMenu } from "../ChatViewMenu";
import { useDensity } from "./api";
import { importsAsSources, isPrivateLabel, privateLabel, useReviewImports } from "../privateColumns";
import { ChatIndex, useChatIndex, type IndexEntry } from "../ChatIndex";
import { useScopeEditor, useScopes } from "../scope/ScopeWindows";
import { DensityStrip } from "./DensityStrip";
import { ExcerptsSection, useExcerpts, useTimeSlice } from "./excerpts";
import { formatLayerChoice, layersParam, parseLayerChoice, withLayer } from "./layerChoice";
import { AddChat, GoToDate, MAX_COLUMNS, SideBar } from "./SideActions";
import { SideTabs } from "./SideTabs";
import { SearchResults } from "./SearchResults";
import { dayLabel, validZone, zonedToUtc } from "./rows";
import { TimelineSide } from "./SidePanel";
import { TimelineChatTab, type LinkAsk } from "./ChatTab";
import { TimelineGrid, type Jump } from "./TimelineGrid";
import type { Grouping, TimelineColumn, TimelineMessage } from "./types";
import { useTimelineNotes } from "./useTimelineNotes";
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
  // Private imports keep their times as written (no timezone): shown as such unless another zone is chosen.
  const allPrivate = sources.length > 0 && sources.every(isPrivateLabel);
  // Time slices are kept as excerpts of filed chats: not offered while a private import is a column.
  const canSlice = !sources.some(isPrivateLabel);
  const zone = tzSetting || (allPrivate ? "UTC" : browserZone());
  const viewId = Number(params.get("view")) || undefined;
  const tlParam = params.get("tl");
  const layerChoice = useMemo(() => parseLayerChoice(tlParam, sources), [tlParam, sources]);
  const layers = layersParam(layerChoice, sources);
  // Private imports' Confidential / Ignored sections opened message by message (?open=4,9); others are folded.
  const openParam = params.get("open") ?? "";
  const opened = useMemo(() => new Set(openParam.split(",").map(Number).filter(n => Number.isInteger(n) && n > 0)), [openParam]);
  const reveal = [...opened].sort((a, b) => a - b).join(",");
  // Case scope: out-of-scope stretches opened message by message (?scope=<key>,<key>); others are one row each.
  const scopeParam = params.get("scope") ?? "";
  const scopeOpen = useMemo(() => scopeParam.split(",").filter(k => /^\d*_\d*$/.test(k)).sort().join(","), [scopeParam]);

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
  const imports = useReviewImports(code);
  const pickable = useMemo(() => [...(list.data?.sources ?? []), ...importsAsSources(imports.data)], [list.data, imports.data]);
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
  // The Chat tab: the chat picked at the top of its column (?chat=), else the selected message's chat.
  const chatParam = params.get("chat") ?? "";
  const pickedChat = sources.includes(chatParam) ? chatParam : column?.label;
  const pickedColumn = columns.find((c) => c.label === pickedChat);
  const [tab, setTab] = useState("message");
  // Search results and the marked sections are tabs of the panel once asked for.
  const [found, setFound] = useState<{ q: string; key: string; n: number }>();
  const [marked, setMarked] = useState(0);
  const excerpts = useExcerpts(code).data?.length;
  const [ask, setAsk] = useState<LinkAsk>();
  const pickChat = useCallback((label: string) => {
    setQuery({ chat: label }, true);
    setTab("chat");
  }, [setQuery]);

  // Selecting a message: the Chat tab follows its chat.
  const onSelect = useCallback((m: TimelineMessage) => setQuery({ msg: m.id, at: null, chat: null }, true), [setQuery]);
  const notes = useTimelineNotes({ code, sources, columns, tz: zone, selected: msg, onSelect });
  const slice = useTimeSlice({ code, sources, columns, tz: zone, messagesRef: notes.messagesRef });
  const people = useQuery({ queryKey: [`proceedings/${code}/chats/colours`],
    queryFn: () => api<Person[]>(`proceedings/${code}/chats/colours`) }).data;
  // Each column's senders get the colours they have in their own chat.
  const colours = useMemo(() => columns.map(c => c.senders?.length
    ? paletteStyles(people, c.senders, c.owner ?? undefined) : undefined), [columns, people]);
  // Chat text filed as evidence from a private import: tagged on its messages, as in the import itself.
  const index = useChatIndex(code).data?.entries;
  const filedAt = useMemo(() => {
    const out = new Map<string, IndexEntry[]>();
    for (const e of index ?? []) {
      if (e.kind !== "evidence") continue;
      for (const [a, b] of e.ranges) for (let s = a; s <= b; s++) {
        const key = `${e.review}:${s}`;
        out.set(key, [...(out.get(key) ?? []), e]);
      }
    }
    return out;
  }, [index]);
  const shownReviews = useMemo(() => columns.map(c => c.review).filter((r): r is number => r != null), [columns]);
  const onSection = useCallback((s: { id: number }, open: boolean) => {
    const next = new Set(opened);
    if (open) next.add(s.id); else next.delete(s.id);
    setQuery({ open: [...next].sort((a, b) => a - b).join(",") }, true);
  }, [opened, setQuery]);
  const onFold = useCallback((key: string, open: boolean) => {
    const next = new Set(scopeOpen ? scopeOpen.split(",") : []);
    if (open) next.add(key); else next.delete(key);
    setQuery({ scope: [...next].sort().join(",") }, true);
  }, [scopeOpen, setQuery]);
  const [editScope, scopeEditor] = useScopeEditor(code, zone);
  // Right-click in the time column: start or end the case scope here, for every chat of the case.
  const windows = useScopes(code).data?.scopes;
  const gutterMenu = useCallback((row: { first: number; last: number }) => {
    const first = new Date(row.first).toISOString();
    const after = new Date(row.last + 1).toISOString();
    // An Included window open at one end is completed here, not answered by a second window: two Included windows
    // ("from S" and "until E") would together cover all time.
    const open = (side: "start" | "end") => [...(windows ?? [])].reverse().find(w => w.enabled && w.mode === "include"
      && w[side] == null && (side === "start" ? w.end != null && Date.parse(w.end) > row.first
        : w.start != null && Date.parse(w.start) < row.last + 1));
    const startOf = open("start");
    const endOf = open("end");
    return [
      { key: "scope-start", label: startOf ? `Scope starts here (${startOf.name || "Included window"})…` : "Scope starts here…",
        onSelect: () => editScope(startOf ? { ...startOf, start: first } : { mode: "include", start: first }) },
      { key: "scope-end", label: endOf ? `Scope ends here (${endOf.name || "Included window"})…` : "Scope ends here…",
        onSelect: () => editScope(endOf ? { ...endOf, end: after } : { mode: "include", end: after }) },
      { type: "divider" as const },
      { key: "exclude-before", label: "Exclude before here…", onSelect: () => editScope({ mode: "exclude", end: first }) },
      { key: "exclude-after", label: "Exclude after here…", onSelect: () => editScope({ mode: "exclude", start: after }) },
    ];
  }, [editScope, windows]);
  const extras = useMemo(
    () => ({
      ...notes.extras,
      onSection,
      onFold,
      gutterMenu,
      links: (m: TimelineMessage) => {
        const review = columns[m.col]?.review;
        const filed = review != null && !m.section ? filedAt.get(`${review}:${m.seq}`) : undefined;
        return <>
          {notes.extras.links?.(m)}
          {filed?.map(e => <RefLink key={e.key} className="ctl-evidence-tag chat-small" to={evidenceUrl(code, e.evidence!)}
            title={`In evidence: ${e.label}`}><FileDoneOutlined /> {e.evidence}</RefLink>)}
        </>;
      },
      original: (m: TimelineMessage) => columns[m.col] && chatUrl(code, columns[m.col].label, { msg: m.seq }),
      colour: (m: TimelineMessage) => m.sender_key ? colours[m.col]?.get(m.sender_key)?.colour : undefined,
      sliced: slice.sliced,
      menu: (m: TimelineMessage) => {
        const c = columns[m.col];
        // Link the sender to a case person, in the Chat tab's People & colours.
        const person = c && m.kind !== "system" && m.sender && (c.review == null || m.sender_key) ? [{
          key: "link-person", label: `Link ${m.name || m.sender} as a person…`,
          onSelect: () => {
            pickChat(c.label);
            setAsk((a) => ({ label: c.label, sender: m.sender, key: m.sender_key, n: (a?.n ?? 0) + 1 }));
          },
        }, { key: "chat-details", label: "Chat details and settings", onSelect: () => pickChat(c.label) }] : [];
        return [...notes.extras.menu(m), ...(person.length ? [{ type: "divider" as const }, ...person] : []),
          ...(canSlice ? [{ type: "divider" as const }, ...slice.menu(m)] : [])];
      },
    }),
    [notes.extras, colours, slice.sliced, slice.menu, canSlice, onSection, onFold, gutterMenu, columns, filedAt, code, pickChat],
  );
  // Other columns: message ids ("<col>:<seq>") and the open view no longer apply.
  const setSources = (labels: string[]) => {
    slice.setSlice(null);
    setQuery({ sources: labels.join(","), msg: null, view: null });
  };

  const starts = columns.map((c) => c.coverage_start).filter(Boolean) as string[];
  const ends = columns.map((c) => c.coverage_end).filter(Boolean) as string[];
  const firstAt = starts.sort()[0];
  const lastAt = ends.sort()[ends.length - 1];
  const onLayer = useCallback(
    (label: string, layer: number | null) => setQuery({ tl: formatLayerChoice(withLayer(layerChoice, label, layer), sources) }, true),
    [setQuery, layerChoice, sources],
  );

  const searched = found?.key === gridKey ? found : undefined;
  const move = (label: string, by: number) => {
    const next = [...sources];
    const i = next.indexOf(label);
    [next[i], next[i + by]] = [next[i + by], next[i]];
    setSources(next);
  };
  const goToLocal = (local: string) => {
    const ms = zonedToUtc(local, zone);
    if (ms != null) goTo({ at: new Date(ms).toISOString() });
    return ms != null;
  };
  const marks = (
    <ChatIndex code={code} tz={zone} current={shownReviews} opened={opened}
      onGoTime={(iso) => goTo({ at: iso })}
      onToggle={(e, open) => onSection(e, open)}
      onGo={(e) => {
        const label = e.kind === "court" ? e.source : e.review != null ? privateLabel(e.review) : null;
        if (!label) return;
        const col = sources.indexOf(label);
        if (e.msg == null || !e.start) return;
        if (col >= 0) goTo({ msg: `${col}:${e.msg}` });
        else setQuery({ sources: [...sources, label].slice(-MAX_COLUMNS).join(","), msg: null, at: e.start, view: null });
      }} />
  );

  return (
    <Workspace
      id="chat-timeline"
      reveal={{ right: msg || (tab === "chat" ? pickedChat : undefined) || (tab === "found" ? searched && `found${searched.n}` : undefined)
        || (tab === "marked" ? `marked${marked}` : undefined) }}
      right={{
        label: "Message and chat details",
        activeTab: tab,
        onTabChange: setTab,
        tabs: [
          {
            key: "message",
            label: "Message",
            children: (
              <TimelineSide code={code} message={selectedMessage} column={column} tz={zone} selected={msg}
                notes={notes.notesFor} originalSignal={notes.original} />
            ),
          },
          {
            key: "chat",
            label: "Chat",
            name: pickedColumn ? `Chat · ${pickedColumn.review != null ? "Private" : pickedColumn.label}` : "Chat",
            children: <TimelineChatTab code={code} column={pickedColumn} ask={ask} />,
          },
          {
            key: "excerpts",
            label: <>Excerpts{excerpts ? <span className="muted num"> {excerpts}</span> : null}</>,
            name: "Excerpts",
            children: (
              <ExcerptsSection code={code} tz={zone} layers={layerChoice} onOpen={(e) => {
                setQuery({ sources: e.parts.map((p) => p.label).join(","), at: e.start_at, msg: null, view: null });
                slice.compareCurrent(e);
              }} />
            ),
          },
          ...(searched ? [{
            key: "found",
            label: "Results",
            children: (
              <SearchResults code={code} sources={sources} q={searched.q} titles={columns.map((c) => c.title || c.label)}
                tz={zone} selected={msg} onHit={(h) => goTo({ msg: h.id })} />
            ),
          }] : []),
          ...(marked ? [{ key: "marked", label: "Marked", name: "Marked sections and dates", children: marks }] : []),
        ],
      }}
    >
      <PageHeader title="Chats" sub={<span className="num">{sources.length} side by side</span>} actions={<>
        <GoToDate zone={zone} disabled={!sources.length} onGo={goToLocal} />
        <AddChat sources={pickable} loading={list.isPending || imports.isPending} error={list.error?.message ?? imports.error?.message}
          chosen={sources} onChange={setSources} />
        <MoreMenu label="More side-by-side actions" items={[
          { key: "first", label: "Go to first message", icon: <VerticalAlignTopOutlined />, disabled: !firstAt, onSelect: () => firstAt && goTo({ at: firstAt }) },
          { key: "last", label: "Go to last message", icon: <VerticalAlignBottomOutlined />, disabled: !lastAt, onSelect: () => lastAt && goTo({ at: lastAt }) },
          ...(canSlice && sources.length ? [slice.keepItem] : []),
          { type: "divider" },
          { key: "marked", label: "Marked sections and dates", icon: <FlagOutlined />, onSelect: () => { setMarked((n) => n + 1); setTab("marked"); } },
        ]} />
      </>} />
      <SideTabs code={code} current={viewId}
        settings={{ columns: sources, grouping, gap_minutes: gapMinutes, display_tz: tzSetting, translations: layerChoice }}
        onOpen={(v) => setQuery({
          sources: v.columns.join(","),
          group: v.grouping,
          gap: v.gap_minutes,
          tz: v.display_tz,
          tl: formatLayerChoice(v.translations ?? {}, v.columns),
          view: v.id,
          msg: null,
          at: null,
        })}
        trailing={<ChatViewMenu code={code} view="side" label={sources.find((s) => !isPrivateLabel(s))} />} />
      {!sources.length ? (
        <EmptyState icon={<ColumnWidthOutlined />} title="Add chats to see them side by side in time order." />
      ) : (
        <>
          <SideBar key={gridKey} grouping={grouping} gapMinutes={gapMinutes} zone={zone} browserZone={browserZone()}
            tz={tzSetting || (allPrivate ? "UTC" : "")}
            day={topDay && dayLabel(Date.parse(`${topDay}T12:00:00Z`), "UTC")}
            // With only private imports the default is "as written" (UTC), so this computer's zone is named.
            onOptions={(p) => setQuery(p.tz === "" && allPrivate ? { ...p, tz: browserZone() } : p, true)}
            onSearch={(q) => {
              setFound(q ? { q, key: gridKey, n: (found?.n ?? 0) + 1 } : undefined);
              setTab((t) => (q ? "found" : t === "found" ? "message" : t));
            }} />
          <div className="chat-stage">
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
                reveal={reveal}
                scopeOpen={scopeOpen}
                onLayer={onLayer}
                pickedChat={pickedChat}
                onPickChat={pickChat}
                onMove={move}
                onRemove={(label) => setSources(sources.filter((l) => l !== label))}
                onSlice={canSlice ? slice.setSlice : undefined}
              />
              <DensityStrip data={density.data} lanes={sources.length} currentDay={topDay} onDay={goToLocal} />
            </div>
            {notes.rangeBar || (canSlice && slice.bar)}
          </div>
          {notes.dialogs}
          {slice.dialog}
          {scopeEditor}
        </>
      )}
    </Workspace>
  );
}
