import { useQuery, useQueryClient } from "@tanstack/react-query";
import { SearchOutlined, UploadOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Skeleton } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/api";
import type { Anchor } from "@caseorg/viewers/pdf/types";
import { useReadOnly } from "@caseorg/viewers/source/readOnly";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatsUrl, chatTimelineUrl, chatUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { RecordLinks } from "../links/RecordLinks";
import { chatMessageId } from "../popout/chatMessageItem";
import { AcrossChats, acrossUrl } from "./AcrossChats";
import { chatKeys, useChatDetail, useChatSources, type ChatRef } from "./api";
import { useChatAiJobs } from "./ChatAiJobs";
import { ChatImport } from "./ChatImport";
import { ChatList } from "./ChatList";
import { useChatTools } from "./ChatTools";
import { ChatViewMenu } from "./ChatViewMenu";
import { useCombinedSelection } from "./CombinedEvidence";
import { FindBar } from "./FindBar";
import { coverage, plural, StatusMark } from "./format";
import { useChatLanguages } from "./languages/api";
import { filterOptions, filterWords } from "./languages/words";
import { useChatMedia } from "./media/api";
import { MediaPanel } from "./media/MediaPanel";
import { MessagePanel } from "./MessagePanel";
import { MessageTimeline } from "./MessageTimeline";
import { ChatReadFailure } from "./ChatReadFailure";
import { MessageNotes } from "./notes/MessageNotes";
import { extendRange, messageMenuItems, seqRange } from "./notes/messageMenu";
import { PeopleBar } from "./PeopleBar";
import { senderKey, useFiledColours } from "./PeopleColours";
import { PersonFilter, personKey, personNames, personOptions } from "./PersonFilter";
import { privateLabel, useReviewImports } from "./privateColumns";
import { ReviewPane } from "./ReviewPane";
import { SettingsPanel } from "./SettingsPanel";
import { SourcePanel } from "./SourcePanel";
import { TranscriptHits } from "./transcripts/TranscriptHits";
import { useTranslationLayer } from "./translations/api";
import { MessageTranslation } from "./translations/MessageTranslation";
import { TranslationPanel } from "./translations/TranslationPanel";
import type { ChatMessage } from "./types";
import { useChatSelection } from "./useChatSelection";
import "./chats.css";

const int = (s: string | null) => (s && /^\d+$/.test(s) ? Number(s) : undefined);

/**
 * Chats workspace (C1, one chat at a time): chat exports + find (left), the messages in export
 * order (centre), message / source / settings (right). All position is URL state:
 * /c/:code/chats/:label?v=&msg=&gen=&q=&sender=&lang=, so Back/Forward and search hits work. ?anchor= (a cited
 * passage, e.g. from an evidence use or a chronology account) opens its parse with its messages selected.
 */
export function ChatsPage() {
  const { code = "", label = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const readOnly = useReadOnly() || !!params.get("from");
  const navigate = useNavigate();
  const location = useLocation();
  // Selecting the same chat or transcript again should still uncover the messages on a phone.
  // Keep this key across filter changes so the search results stay available in the sidebar.
  const visit = location.state?.chatVisit;
  const client = useQueryClient();

  const collection = useCombinedSelection(code);
  const across = !label && params.has("across");
  const review = !label && !across && (int(params.get("review")) || "new");
  const v = int(params.get("v"));
  const gen = int(params.get("gen"));
  const msg = int(params.get("msg"));
  const q = params.get("q") ?? "";
  const person = params.get("person") ?? "";
  const peopleKeys = person ? person.split(",") : [];
  const sender = params.get("sender") ?? "";
  const lang = params.get("lang") ?? ""; // the language filter: a code, "mul" or "unknown"
  const route = { code, label, v, gen };
  const detail = useChatDetail(route);
  const d = detail.data;
  const generation = gen ?? d?.parse?.generation;
  const chat: ChatRef = { ...route, v: d?.version ?? v, gen: generation ?? undefined };
  const filedColours = useFiledColours(route, d);
  const choices = useMemo(() => personOptions((d?.participants ?? []).map(p => {
    const style = filedColours.styles.get(senderKey(p.name, p.phone));
    return { id: p.id, name: p.name, count: p.message_count, owner: p.is_self, detail: p.phone || p.handle, style, party: style?.partyId };
  })), [d?.participants, filedColours.styles]);
  // ?tl=: the translation layer shown under the messages.
  const tl = int(params.get("tl"));
  const layer = useTranslationLayer(chat, tl);

  const sources = useChatSources(code);
  const imports = useReviewImports(code);
  // Entered without a chat: open one, as other screens open on something. The newest Ready filed chat (evidence)
  // comes first, then the newest private import; the import form shows only when there is neither. "Import chat
  // for review" and + Add → Chat export still open the form on purpose (?review=new).
  const landing = !label && !params.has("across") && !params.has("review");
  const defaultChat = useMemo(() => {
    const filed = (sources.data?.sources ?? []).filter((s) => s.status === "ready")
      .sort((a, b) => (b.coverage_end ?? "").localeCompare(a.coverage_end ?? ""))[0];
    if (filed) return chatUrl(code, filed.label, { v: filed.version });
    const newest = imports.data?.[0];
    return newest && `${chatsUrl(code)}?review=${newest.id}`;
  }, [sources.data, imports.data, code]);
  useEffect(() => {
    if (!landing || sources.isPending || imports.isPending) return;
    navigate(defaultChat ?? `${chatsUrl(code)}?review=new`, { replace: true });
  }, [landing, sources.isPending, imports.isPending, defaultChat, code, navigate]);
  const media = useChatMedia(chat, !!label, generation);
  const [tab, setTab] = useState(msg != null ? "message" : "source");
  // ✦ AI view → a job that opens one of the panel's tabs: show that tab, uncovered, on this visit only.
  const [jobReveal, setJobReveal] = useState<{ key: string; n: number } | null>(null);
  const locationKey = useRef(location.key);
  locationKey.current = location.key;
  const showTab = useCallback((t: string) => {
    setTab(t);
    setJobReveal((prev) => ({ key: locationKey.current, n: (prev?.n ?? 0) + 1 }));
  }, []);
  const aiJobs = useChatAiJobs({ code, detail: label ? d : undefined, chat, showTab });
  const languages = useChatLanguages(chat, !!label);
  const timelineKey = `${code}|${label}|${chat.v ?? ""}|${generation ?? ""}|${q}|${sender}|${person}|${lang}`;
  // The selected message as the centre loaded it, tagged with the timeline it came from.
  const [loaded, setLoaded] = useState<{ key: string; m?: ChatMessage }>();
  const onMessage = useCallback((m?: ChatMessage) => setLoaded({ key: timelineKey, m }), [timelineKey]);
  const selected = loaded?.key === timelineKey && loaded.m?.seq === msg ? loaded.m : undefined;
  const pick = useChatSelection({ code, label, d, generation, timelineKey, readOnly, layer: tl });
  const { noteChat, canAnnotate, notes, openDialog, setRange, range } = pick;
  const [original, setOriginal] = useState<{ seq: number; n: number }>();
  // The find bar opens from the toolbar, and by itself while words, a person or a language narrow the chat.
  const [finding, setFinding] = useState(false);
  const narrowed = !!(q || sender || person || lang);

  // A cited passage: open the parse it was cited in, scroll to its first message and select its messages.
  const anchorId = int(params.get("anchor"));
  const resolvedVersion = d?.version;
  const cited = useQuery({
    queryKey: ["anchor", code, anchorId],
    queryFn: () => api<Anchor>(`proceedings/${code}/anchors/${anchorId}`),
    enabled: anchorId != null,
  });
  useEffect(() => {
    const a = cited.data;
    if (!a || a.label !== label || a.version !== resolvedVersion || generation == null) return;
    const seqs = a.segments.map((s) => /^m(\d+)$/.exec(s.block_key ?? "")?.[1]).filter(Boolean).map(Number);
    if (!seqs.length) return;
    if (a.run && a.run.generation !== generation) return setQuery({ gen: a.run.generation }, { replace: true });
    const from = Math.min(...seqs);
    setRange({ chat: label, start: from, end: Math.max(...seqs) });
    setQuery({ anchor: null, msg: from }, { replace: true });
    setTab("message");
  }, [cited.data, label, resolvedVersion, generation, timelineKey]); // eslint-disable-line react-hooks/exhaustive-deps
  /** Change query parameters; null removes one. Pushes a history entry unless `replace`. */
  const setQuery = useCallback(
    (patch: Record<string, string | number | null>, options?: { replace?: boolean; panel?: "centre" | "right" }) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const [k, val] of Object.entries(patch)) {
            if (val == null || val === "") next.delete(k);
            else next.set(k, String(val));
          }
          return next;
        },
        {
          replace: options?.replace,
          state: { chatVisit: options?.panel === "centre" ? location.key : visit, chatDetails: options?.panel === "right" },
        },
      );
    },
    [setParams, location.key, visit],
  );

  // A re-parse finished: refresh the list (counts, coverage, status). The centre reloads by generation.
  const wasPending = useRef(false);
  useEffect(() => {
    if (wasPending.current && d && !d.pending) client.invalidateQueries({ queryKey: chatKeys.list(code) });
    wasPending.current = !!d?.pending;
  }, [d, client, code]);

  const selectMessage = useCallback(
    (seq: number) => {
      setQuery({ msg: seq });
      setTab((t) => (t === "settings" ? t : "message"));
    },
    [setQuery],
  );

  const none = <p className="muted chat-side-pad">Select a chat on the left.</p>;
  const list = sources.data?.sources ?? [];
  const others = list.filter((s) => s.label !== label && s.status === "ready").slice(0, 3).map((s) => s.label);

  const menuFor = (m: ChatMessage) => {
    const target = pick.isSelected(m.seq) ? seqRange(range!) : { from: m.seq, to: m.seq };
    const key = senderKey(m.sender, m.phone);
    const participant = d?.participants.find(p => p.name === m.sender && p.phone === m.phone);
    return [
      ...(canAnnotate ? [{ key: "file", label: "Add to evidence", onSelect: () => pick.exhibitOf(target) }] : []),
      ...(participant && m.kind !== "system" ? [{
        key: "across", label: "Find this person across chats",
        onSelect: () => navigate(acrossUrl(code, [personKey(participant.id, filedColours.styles.get(key)?.partyId)])),
      }, {
        key: "filter-person", label: "Filter by this person",
        onSelect: () => setQuery({ person: personKey(participant.id, filedColours.styles.get(key)?.partyId),
          sender: "", msg: null, q: "" }, { panel: "centre" }),
      }] : []),
      ...(d?.parse?.current && filedColours.styles.has(key) && m.kind !== "system"
        ? [{ key: "person", label: "Link as a person", onSelect: () => filedColours.openLink(key) }] : []),
      ...messageMenuItems({
      target,
      canExtend: range?.chat === label,
      onNote: canAnnotate ? () => openDialog("note", target) : undefined,
      onTag: canAnnotate ? () => openDialog("tag", target) : undefined,
      evidenceActions: pick.evidenceFor(target),
      court: pick.court(target),
      onStart: () => setRange({ chat: label, start: m.seq, end: m.seq }),
      onExtend: () => setRange((r) => extendRange(r, label, m.seq)),
      onCopyText: () => pick.copyRange(target),
      onCopyLink: () => pick.copy(window.location.origin + chatUrl(code, label, { v: d?.version, gen: chat.gen, msg: m.seq }), "Link"),
      open: m.sent_at && d?.parse?.current
        ? {
            label: "Open in side-by-side timeline",
            onSelect: () => navigate(chatTimelineUrl(code, { sources: [label, ...others], msg: `0:${m.seq}` })),
          }
        : { label: "Open in side-by-side timeline", reason: m.sent_at ? "The timeline uses the current reading" : "This message has no readable time" },
      onOriginal: () => {
        setQuery({ msg: m.seq }, { panel: "right" });
        setTab("message");
        setOriginal((o) => ({ seq: m.seq, n: (o?.n ?? 0) + 1 }));
      },
    })];
  };
  // Side by side: the open chat or private import first, then other Ready chats and private imports (at most four).
  const everyChat = [
    ...list.filter((s) => s.status === "ready").map((s) => s.label),
    ...(imports.data ?? []).map((i) => privateLabel(i.id)),
  ];
  const first = label || (typeof review === "number" ? privateLabel(review) : "");
  const sideBySide = first ? [first, ...everyChat.filter((l) => l !== first)].slice(0, label ? 1 : 4) : everyChat.slice(0, 4);

  const tools = useChatTools(code, list, label || undefined);
  const total = list.length + (imports.data?.length ?? 0);
  const importing = review === "new";
  const failedFirstRead = generation == null && d?.status === "failed" && !d.pending;
  const emptyRead = !!d?.parse?.current && d.message_count === 0 && !d.pending;
  const reread = d?.parse?.current && !d.pending
    ? d.warnings.find((w) => w.code === "last_parse_failed" || w.code === "last_parse_empty")
    : undefined;

  return (
    <Workspace
      id="chats"
      limits={{ left: { def: 260, min: 230 } }}
      reveal={{
        inlineRight: msg,
        right:
          (location.state?.chatDetails && location.key) ||
          (jobReveal?.key === location.key ? `job${jobReveal.n}` : undefined),
        centre: across ? "across" : review ? String(review) : label ? [code, label, v, gen, msg, visit].join("|") : "",
      }}
      left={{
        label: "Chats",
        content: (
          <ChatList code={code} review={typeof review === "number" ? review : undefined} across={across}
            index={{ onGo: (e) => e.kind === "court" && e.source ? navigate(chatUrl(code, e.source, { msg: e.msg }))
              : e.review != null && navigate(`${chatsUrl(code)}?review=${e.review}${e.msg != null ? `&msg=${e.msg}` : ""}`) }}
            sources={list}
            loading={sources.isPending}
            error={sources.error?.message}
            selected={label || undefined}
            onSelect={(s) => navigate(chatUrl(code, s.label, { v: s.version }), { state: { chatVisit: location.key } })}
            onSettings={(s) => {
              navigate(chatUrl(code, s.label, { v: s.version }), { state: { chatDetails: true } });
              setTab("settings");
            }}
          />
        ),
      }}
      right={review ? undefined : {
        label: "Message and chat details",
        activeTab: tab,
        onTabChange: setTab,
        popOut: tab === "message" && msg != null && d
          ? { kind: "chat-message", code, id: chatMessageId({ label, seq: msg, v: d.version, gen: generation ?? undefined }) }
          : undefined,
        tabs: [
          {
            key: "message",
            label: "Message",
            children: label ? (
              <MessagePanel
                chat={chat}
                detail={d}
                generation={generation}
                seq={msg}
                message={selected}
                originalSignal={original}
                notes={(m) => (
                  <>
                    {layer && <MessageTranslation chat={chat} layer={layer} m={m} />}
                    {noteChat && (
                      <MessageNotes
                        chat={noteChat}
                        notes={notes}
                        seq={m.seq}
                        onAddNote={() => openDialog("note", { from: m.seq, to: m.seq })}
                        onAddTag={() => openDialog("tag", { from: m.seq, to: m.seq })}
                        readOnly={!canAnnotate}
                        evidenceActions={pick.evidenceFor({ from: m.seq, to: m.seq }) ?? []}
                      />
                    )}
                  </>
                )}
              />
            ) : (
              none
            ),
          },
          {
            key: "source",
            label: "Source",
            children: d ? (
              <SourcePanel code={code} detail={d} onSender={(name) => setQuery({ sender: name, person: "" })} />
            ) : (
              none
            ),
          },
          {
            key: "media",
            label: "Media",
            children: d ? <MediaPanel chat={chat} media={media.data} error={media.error} /> : none,
          },
          {
            key: "settings",
            label: "Settings",
            children: d ? <SettingsPanel key={`${d.label}:${d.version}:${d.profile_key}:${d.self_name}`} chat={chat} detail={d}
              job={aiJobs.settingsJob} onJobTaken={aiJobs.takeSettingsJob} /> : none,
          },
          {
            key: "translation",
            label: "Translation",
            children: d ? (
              <TranslationPanel chat={chat} platform={d.platform} layerId={tl} onLayer={(id) => setQuery({ tl: id }, { replace: true })} range={range ? seqRange(range) : undefined} />
            ) : (
              none
            ),
          },
        ],
      }}
    >
      <PageHeader title="Chats" sub={sources.isSuccess && imports.isSuccess &&
        <span className="num chat-case-count" title={`${total} in this case`}>{total}<span> in this case</span></span>
      } actions={<>
        <span className="chat-view-choice">
          <ChatViewMenu code={code} view="single" label={label || undefined} version={d?.version} sideBySide={sideBySide} />
        </span>
        {landing ? null : importing ? <Button onClick={() => navigate(defaultChat ?? `/c/${code}/evidence`)}>Cancel</Button> : <>
          <Button type="primary" className="chat-add-file" aria-label="Import chat" icon={<UploadOutlined />}
            onClick={() => navigate(`${chatsUrl(code)}?review=new`)}><span>Import<span className="chat-add-suffix"> chat</span></span></Button>
          <MoreMenu label="More chat actions" items={tools.items} />
        </>}
      </>} />
      {tools.windows}
      {/* Don't present a usable file form while a pending landing redirect can still discard it. */}
      {landing ? <Skeleton active className="chat-pad" /> : importing ? <ChatImport key={code + location.key} code={code} />
        : across ? <AcrossChats key={code} code={code} people={peopleKeys} selection={collection} /> : review ? (
        <ReviewPane key={code + ":" + review + ":" + location.key} code={code} id={review} />
      ) : detail.isError ? (
        <Alert
          className="chat-pad"
          type="error"
          showIcon
          title={
            detail.error instanceof ApiError && detail.error.status === 404
              ? gen
                ? `Parse ${gen} of ${label} is not available. It may have failed or not finished.`
                : `${label} is not a chat in ${code}.`
              : detail.error.message
          }
        />
      ) : !d ? (
        <Skeleton active className="chat-pad" />
      ) : (
        <>
          <Toolbar>
            <h2 className="chat-title" title={`${d.title || d.item_title} · ${d.platform_label}, ${plural(d.message_count, "message")}, ${coverage(d.coverage_start, d.coverage_end)}`}>{d.title || d.item_title}</h2>
            <RefLink className="id" to={evidenceUrl(code, d.label)} title="Open in the evidence register">{d.label}</RefLink>
            <RecordLinks code={code} source={`chat:${d.label}`} />
            {d.status !== "ready" && (
              <StatusMark status={d.status} label={d.pending ? "Reading a new parse" : d.status_label} running={d.pending} />
            )}
            <span className="toolbar-spacer" />
            {filedColours.control}
            <Button type="text" icon={<SearchOutlined />} aria-label="Find in this chat" title="Find in this chat"
              aria-expanded={finding || narrowed} disabled={narrowed} onClick={() => setFinding(!finding)} />
          </Toolbar>
          {(finding || narrowed) && (
            <FindBar key={label} q={q} sender={sender || person} language={lang} languages={filterOptions(languages.data)}
              personFilter={<PersonFilter options={choices} value={peopleKeys} legacySender={sender}
                onChange={keys => setQuery({ person: keys.join(","), sender: "", msg: null }, { panel: "centre" })} />}
              onChange={(next) => setQuery(next.sender === "" ? { ...next, person: "" } : next)}>
              {(searched) => (
                <TranscriptHits chat={chat} q={searched} selected={msg} onJump={(seq) => {
                  setQuery({ q: "", sender: "", person: "", lang: "", msg: seq }, { panel: "centre" });
                  setFinding(true);
                  setTab("message");
                }} />
              )}
            </FindBar>
          )}
          <PeopleBar people={choices} value={peopleKeys}
            onChange={keys => setQuery({ person: keys.join(","), sender: "", msg: null }, { panel: "centre" })}>
            <span title="Times shown are the exporting device's clock">
              Times: {d.parse?.settings?.timezone ?? d.timezone}
              {d.parse?.current && d.timezone === d.parse.settings?.timezone && !d.timezone_confirmed && " (assumed)"}
            </span>
          </PeopleBar>
          {gen != null && d.parse && !d.parse.current && (
            <Alert
              banner
              type="warning"
              title={
                <>
                  Showing an older parse (generation {gen}).{" "}
                  <RefLink to={chatUrl(code, d.label, { v: d.version })}>Show the current parse</RefLink>
                </>
              }
            />
          )}
          {narrowed && (
            <div className="chat-filterbar">
              <span>Showing only messages
              {person && <> from <b>{personNames(choices, peopleKeys)}</b></>}
              {sender && <> from <b>{sender}</b></>}
              {q && <> matching “<b>{q}</b>”</>}
              {lang && <> {filterWords(lang)}</>}.</span>
              {person && <Button type="link" size="small" onClick={() => navigate(acrossUrl(code, peopleKeys))}>Find across chats</Button>}
              <Button type="link" size="small" onClick={() => setQuery({ q: "", sender: "", person: "", lang: "" })}>
                Show all
              </Button>
            </div>
          )}
          {reread && !emptyRead && (
            <Alert banner type="warning" title={reread.code === "last_parse_empty"
              ? "The latest attempt found no messages. Showing the last successful reading."
              : "The latest attempt failed. Showing the last successful reading."}
              action={<Button size="small" onClick={() => showTab("source")}>See why</Button>} />
          )}
          <div className="chat-stage">
            {failedFirstRead || emptyRead ? <ChatReadFailure
              key={timelineKey} chat={chat} readOnly={readOnly} empty={emptyRead}
              reason={reread?.message ?? d.warnings.find((w) => w.code === "failed")?.message}
              settings={() => showTab("settings")}
            /> : <MessageTimeline
              key={timelineKey}
              messageLinks={pick.messageLinks}
              senderStyles={filedColours.styles}
              chat={chat}
              generation={generation}
              filter={{ q, sender, person, language: lang }}
              msg={msg}
              onSelect={selectMessage}
              onMessage={onMessage}
              marks={pick.markIndex}
              inRange={pick.isSelected}
              onExtend={(seq) => setRange((r) => extendRange(r, label, seq, msg != null ? { chat: label, seq: msg } : undefined))}
              menuFor={menuFor}
              rowsRef={pick.rowsRef}
              translation={layer}
              media={media.bySeq}
              partOf={media.data?.part_of}
            />}
            {pick.bar}
          </div>
          {pick.dialogs}
        </>
      )}
      {aiJobs.windows}
    </Workspace>
  );
}
