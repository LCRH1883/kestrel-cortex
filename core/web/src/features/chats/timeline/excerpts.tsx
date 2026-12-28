import { CloseOutlined, CopyOutlined, DeleteOutlined, FieldTimeOutlined, FilePdfOutlined, VerticalAlignBottomOutlined, VerticalAlignTopOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Modal, Spin } from "antd";
import { useEffect, useState, type MutableRefObject } from "react";
import { api } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { ExhibitPdfModal } from "../exhibits/ExhibitPdfModal";
import { plural, utc } from "../format";
import { messageLine } from "../notes/messageMenu";
import { limitWords } from "./dragSlice";
import { withTranslationLine, type LayerChoice } from "./layerChoice";
import { withTranscriptLines } from "./voiceNotes";
import { clock, dateLabel, dayKey, sameReadings, sliceBounds } from "./rows";
import type { TimelineColumn, TimelineMessage, TimelinePage } from "./types";

/** A time slice kept in this case: one part (an anchor over whole messages) per chat with messages in it. */
export interface Excerpt {
  id: number;
  title: string;
  start_at: string;
  end_at: string;
  display_tz: string;
  note: string;
  created_at: string;
  created_by: string | null;
  parts: {
    id: number;
    label: string;
    version: number;
    title: string;
    from_seq: number;
    to_seq: number;
    messages: number;
    anchor_id: number;
    generation: number | null;
    offset_seconds: number;
  }[];
  hidden_parts: number;
}

/** A slice being chosen: effective instants (ISO), start ≤ end once both are set. */
export interface Slice {
  start: string;
  end: string;
}

const excerptsKey = (code: string) => ["chat-excerpts", code] as const;
const base = (code: string) => `proceedings/${code}/chats/excerpts`;

export function useExcerpts(code: string) {
  return useQuery({ queryKey: excerptsKey(code), queryFn: () => api<Excerpt[]>(base(code)) });
}

/** "2026-03-03T09:00" in a zone, for a datetime-local input. */
const localInput = (iso: string, tz: string) => {
  const ms = Date.parse(iso);
  return `${dayKey(ms, tz)}T${clock(ms, tz)}`;
};

/** "3 Mar 2026, 09:00–11:00" (or across days, both dates) in a zone. */
export function sliceLabel(s: Slice, tz: string) {
  const a = Date.parse(s.start);
  const b = Date.parse(s.end);
  const sameDay = dayKey(a, tz) === dayKey(b, tz);
  return sameDay
    ? `${dateLabel(a, tz)}, ${clock(a, tz)}–${clock(b, tz)}`
    : `${dateLabel(a, tz)} ${clock(a, tz)} – ${dateLabel(b, tz)} ${clock(b, tz)}`;
}

const ordered = (a: string, b: string): Slice => (Date.parse(a) <= Date.parse(b) ? { start: a, end: b } : { start: b, end: a });

/**
 * Choosing a time slice across all columns ("Start time slice here", "End time slice here"), keeping it as an
 * excerpt, and the Excerpts tab of the right panel.
 */
export function useTimeSlice({
  code,
  sources,
  columns,
  tz,
  messagesRef,
}: {
  code: string;
  sources: string[];
  columns: TimelineColumn[];
  tz: string;
  messagesRef: MutableRefObject<TimelineMessage[]>;
}) {
  const { message } = AntApp.useApp();
  const ready = sources.length > 0 && sources.length === columns.length && columns.every((c, i) => c.label === sources[i]);
  const sourceKey = JSON.stringify([code, sources]);
  const readingKey = JSON.stringify(columns.map(c => [c.version, c.generation, c.offset_seconds]));
  const [selection, select] = useState<{ bounds: Slice; sources: string; reading?: string } | null>(null);
  const [keeping, setKeeping] = useState<Slice | null>(null);
  const setSlice = (bounds: Slice | null) => select(bounds ? { bounds, sources: sourceKey, reading: readingKey } : null);
  // An explicit live comparison may change the columns. Bind it once the requested chats have loaded.
  const compareCurrent = (e: Excerpt) => select({
    bounds: { start: e.start_at, end: e.end_at },
    sources: JSON.stringify([code, e.parts.map(p => p.label)]),
  });
  const slice = ready && selection?.sources === sourceKey &&
    (!selection.reading || selection.reading === readingKey) ? selection.bounds : null;
  useEffect(() => {
    if (ready && selection?.sources === sourceKey && !selection.reading) select({ ...selection, reading: readingKey });
  }, [ready, selection, sourceKey, readingKey]);
  useEffect(() => setKeeping(null), [sourceKey, readingKey, tz]);

  const inSlice = (m: TimelineMessage) => {
    if (!slice) return false;
    const t = Date.parse(m.at);
    return t >= Date.parse(slice.start) && t <= Date.parse(slice.end);
  };
  const textOf = async (s: Slice) => {
    const a = Date.parse(s.start);
    const b = Date.parse(s.end);
    const params = new URLSearchParams({
      sources: sources.join(","), around: s.start, limit: "300",
      layers: columns.map(c => c.translation?.id ?? "").join(","),
    });
    const rows: TimelineMessage[] = [];
    for (;;) {
      const page = await api<TimelinePage>(`proceedings/${code}/chats/timeline?${params}`);
      if (!sameReadings(page.columns, columns))
        throw new Error("The timeline changed. Reload before copying.");
      rows.push(...page.messages);
      if (!page.has_after || !page.after_cursor || Date.parse(rows.at(-1)!.at) > b) break;
      params.delete("around");
      params.set("after", page.after_cursor);
    }
    return rows
      .filter((m) => Date.parse(m.at) >= a && Date.parse(m.at) <= b)
      .map((m) =>
        withTranscriptLines(
          withTranslationLine(
            `${columns[m.col]?.title || columns[m.col]?.label || m.col} · ${messageLine(m, clock(Date.parse(m.at), tz))}`,
            m.translation,
          ),
          m.transcripts,
        ),
      )
      .join("\n");
  };

  const menu = (m: TimelineMessage): ContextMenuItem[] => [
    {
      key: "slice-start",
      label: "Start time slice here",
      icon: <VerticalAlignTopOutlined />,
      onSelect: () => setSlice({ start: m.at, end: m.at }),
    },
    {
      key: "slice-end",
      label: "End time slice here",
      icon: <VerticalAlignBottomOutlined />,
      disabled: !slice,
      reason: "Start a time slice first",
      onSelect: () => slice && setSlice(ordered(slice.start, m.at)),
    },
  ];

  const bar = slice ? (
    <div className="bulk-bar chat-rangebar" role="group" aria-label="Time slice">
      <span role="status">
        <b>Time slice:</b> {sliceLabel(slice, tz)} ({tz}), all {plural(sources.length, "chat")}
      </span>
      <Button size="small" type="text" icon={<FieldTimeOutlined />} onClick={() => setKeeping(slice)}>Keep as excerpt…</Button>
      <Button size="small" type="text" icon={<CopyOutlined />} onClick={() =>
        textOf(slice).then(text => navigator.clipboard.writeText(text)).then(
          () => message.success("Text copied"),
          (e) => message.error(e.message || "Could not copy the text"),
        )}>Copy text</Button>
      <Button size="small" type="text" icon={<CloseOutlined />} aria-label="Clear" title="Clear" onClick={() => setSlice(null)} />
    </div>
  ) : null;

  const dialog = ready && keeping ? (
    <KeepExcerptModal
      code={code}
      sources={sources}
      columns={columns}
      tz={tz}
      initial={keeping}
      onClose={() => setKeeping(null)}
      onKept={() => (setKeeping(null), setSlice(null))}
    />
  ) : null;

  /** Type the times instead of choosing two messages (a ⋯ menu item, so the toolbar keeps one main button). */
  const keepItem: ContextMenuItem = {
    key: "time-slice", label: "Time slice…", icon: <FieldTimeOutlined />, disabled: !ready,
    onSelect: () => {
      const first = messagesRef.current[0]?.at ?? new Date().toISOString();
      setKeeping(slice ?? { start: first, end: first });
    },
  };

  return { slice, setSlice, compareCurrent, sliced: inSlice, menu, bar, dialog, keepItem };
}

function KeepExcerptModal({
  code,
  sources,
  tz,
  initial,
  columns,
  onClose,
  onKept,
}: {
  code: string;
  sources: string[];
  tz: string;
  initial: Slice;
  columns: TimelineColumn[];
  onClose: () => void;
  onKept: () => void;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [title, setTitle] = useState("");
  const [start, setStart] = useState(localInput(initial.start, tz));
  const [end, setEnd] = useState(localInput(initial.end, tz));
  const [note, setNote] = useState("");
  const [startChoice, chooseStart] = useState<number>();
  const [endChoice, chooseEnd] = useState<number>();
  const starts = sliceBounds(start, tz, initial.start, false);
  const ends = sliceBounds(end, tz, initial.end, true);
  const startMs = starts.length === 1 ? starts[0] : startChoice;
  const endInclusive = ends.length === 1 ? ends[0] : endChoice;
  const options = (choices: number[], choose: (ms: number) => void, value?: number) =>
    choices.length === 0 ? <p role="alert">Enter a valid local time.</p> : choices.length > 1 && (
      <select aria-label="Choose the UTC instant" value={value ?? ""} onChange={e => choose(Number(e.target.value))}>
        <option value="" disabled>Repeated hour — choose an instant</option>
        {choices.map(ms => <option key={ms} value={ms}>{utc(new Date(ms).toISOString())}</option>)}
      </select>
    );
  const ordered = startMs != null && endInclusive != null && endInclusive >= startMs;
  const over = ordered ? limitWords({ start: startMs, end: endInclusive }) : "";
  const valid = ordered && !over;
  const keep = useMutation({
    mutationFn: () =>
      api<Excerpt>(base(code), {
        method: "POST",
        body: JSON.stringify({
          sources,
          readings: columns.map(c => [c.version, c.generation, c.offset_seconds]),
          start: new Date(startMs!).toISOString(),
          end: new Date(endInclusive!).toISOString(),
          title: title.trim(),
          note: note.trim(),
          display_tz: tz,
        }),
      }),
    onSuccess: (e) => {
      qc.invalidateQueries({ queryKey: excerptsKey(code) });
      const n = e.parts.reduce((sum, p) => sum + p.messages, 0);
      message.success(`Excerpt kept: ${plural(n, "message")} from ${plural(e.parts.length, "chat")}`);
      onKept();
    },
  });
  return (
    <Modal
      open
      title="Keep a time slice as an excerpt"
      okText="Keep excerpt"
      onOk={() => valid && keep.mutate()}
      okButtonProps={{ disabled: !valid, loading: keep.isPending }}
      onCancel={onClose}
      destroyOnHidden
      width={520}
    >
      <div className="chat-form">
        <p className="muted chat-small">
          Every message from the start to the end of the slice, in all {plural(sources.length, "chat")} shown. Times are in {tz}
          , with each chat's clock correction applied.
        </p>
        <label htmlFor="excerpt-start">From</label>
        <Input id="excerpt-start" type="datetime-local" value={start} onChange={(e) => { chooseStart(undefined); setStart(e.target.value); }} />
        {options(starts, chooseStart, startMs)}
        <label htmlFor="excerpt-end">To (edited minutes include the full minute)</label>
        <Input id="excerpt-end" type="datetime-local" value={end} onChange={(e) => { chooseEnd(undefined); setEnd(e.target.value); }} />
        {options(ends, chooseEnd, endInclusive)}
        {startMs != null && endInclusive != null && !valid && (
          <p className="chat-small" role="alert">
            {over || "The end is before the start."}
          </p>
        )}
        {valid && <p>Exact interval · {utc(new Date(startMs!).toISOString())} – {utc(new Date(endInclusive!).toISOString())}</p>}
        <label htmlFor="excerpt-title">Title (optional)</label>
        <Input id="excerpt-title" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Excerpt title" />
        <label htmlFor="excerpt-note">Note (optional)</label>
        <Input.TextArea id="excerpt-note" autoSize={{ minRows: 2, maxRows: 6 }} maxLength={10000} value={note} onChange={(e) => setNote(e.target.value)} />
        {keep.isError && <Alert type="error" showIcon title={keep.error.message} />}
      </div>
    </Modal>
  );
}

/** Right panel: excerpts kept in this case. Open one to go to its start with its slice shown. */
export function ExcerptsSection({
  code,
  tz,
  layers,
  onOpen,
}: {
  code: string;
  tz: string;
  /** The translation shown per chat right now, offered when an exhibit PDF is made. */
  layers?: LayerChoice;
  onOpen: (e: Excerpt) => void;
}) {
  const { modal } = AntApp.useApp();
  const list = useExcerpts(code);
  const [saved, setSaved] = useState<Excerpt | null>(null);
  const [exhibit, setExhibit] = useState<Excerpt | null>(null);
  const qc = useQueryClient();
  const remove = useMutation({
    mutationFn: (id: number) => api(`${base(code)}/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: excerptsKey(code) }),
  });
  const rows = list.data ?? [];
  return (
    <PanelSection title="Excerpts" count={rows.length}>
      {list.isPending && <Spin size="small" style={{ display: "block", margin: 16 }} />}
      {list.isError && <Alert type="error" showIcon title={list.error.message} style={{ margin: "0 12px" }} />}
      {!list.isPending && !rows.length && (
        <p className="muted chat-side-pad">
          None yet. Drag up or down in the time column, or right-click a message, choose Start time slice here, then End
          time slice here on another.
        </p>
      )}
      <ul className="ctl-excerpts" aria-label="Excerpts">
        {rows.map((e) => (
          <li key={e.id} className="ctl-excerpt">
            <Button type="link" size="small" className="ctl-excerpt-open" onClick={() => setSaved(e)}>
              {e.title || sliceLabel({ start: e.start_at, end: e.end_at }, tz)}
            </Button>
            {e.title && <div className="muted chat-small">{sliceLabel({ start: e.start_at, end: e.end_at }, tz)}</div>}
            <ul className="ctl-excerpt-parts">
              {e.parts.map((p) => (
                <li key={p.id} className="chat-small">
                  <RefLink to={chatUrl(code, p.label, { v: p.version, gen: p.generation ?? undefined, anchor: p.anchor_id })} title="Open these messages in the single chat">
                    {p.title || p.label}
                  </RefLink>{" "}
                  <span className="muted">
                    {p.from_seq === p.to_seq ? `message ${p.from_seq}` : `messages ${p.from_seq}–${p.to_seq}`}
                  </span>
                </li>
              ))}
              {e.hidden_parts > 0 && <li className="muted chat-small">{plural(e.hidden_parts, "chat")} not in this case any more</li>}
            </ul>
            {e.note && <div className="chat-text chat-small">{e.note}</div>}
            <MoreMenu label={`Actions for excerpt ${e.title || e.id}`} className="ctl-excerpt-more" items={[
              { key: "pdf", label: "Make exhibit PDF…", icon: <FilePdfOutlined />, disabled: !e.parts.length || e.hidden_parts > 0,
                reason: "Some of its chats are not in this case any more", onSelect: () => setExhibit(e) },
              { type: "divider" },
              { key: "delete", label: "Delete excerpt…", icon: <DeleteOutlined />, danger: true, onSelect: () => modal.confirm({
                title: "Delete this excerpt?", content: "Notes and evidence on its messages stay.", okText: "Delete",
                okButtonProps: { danger: true }, onOk: () => remove.mutateAsync(e.id),
              }) },
            ]} />
          </li>
        ))}
      </ul>
      <Modal open={!!saved} title={saved?.title || "Saved excerpt"} onCancel={() => setSaved(null)} footer={null}>
        {saved?.parts.map(p => (
          <p key={p.id}>
            <RefLink to={chatUrl(code, p.label, { v: p.version, gen: p.generation ?? undefined, anchor: p.anchor_id })}>
              {p.label} v{p.version} · reading {p.generation} · messages {p.from_seq}–{p.to_seq}
            </RefLink> · clock adjustment {p.offset_seconds} s
          </p>
        ))}
        {saved && saved.hidden_parts > 0 && <p>Some chats are no longer available here.</p>}
        {saved && <Button onClick={() => { onOpen(saved); setSaved(null); }}>Compare with current timeline (times may differ)</Button>}
      </Modal>
      {exhibit && (
        <ExhibitPdfModal
          code={code}
          target={{ kind: "excerpt", id: exhibit.id, title: exhibit.title, chats: exhibit.parts.map((p) => ({ label: p.label, version: p.version, title: p.title })) }}
          layers={layers}
          onClose={() => setExhibit(null)}
        />
      )}
    </PanelSection>
  );
}
