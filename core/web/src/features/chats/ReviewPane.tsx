import { acrossUrl } from "./AcrossChats";
import { PersonFilter, personKey, personNames, personOptions } from "./PersonFilter";
import { ReviewMatches, matchedText } from "./ReviewMatches";
import { CalendarOutlined, SearchOutlined, LockOutlined, MessageOutlined } from "@ant-design/icons";
import { RecordLinks, evidenceLink, personLink } from "../links/RecordLinks";
import { MessageLinks, reviewIndex, type Filed } from "./MessageLinks";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { LinkSender } from "./LinkSender";
import { PeopleColours, usePalette } from "./PeopleColours";
import { messageSide } from "./messageSide";
import type { Direction } from "./types";
import { Fragment, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Alert, Modal, Button, Checkbox, Input, Pagination, Select, Space, Spin } from "antd";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatsUrl, chatUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { dayLabel, plural } from "./format";
import { ChatImportModal } from "./import/ChatImportModal";

type Mark = "ignore" | "confidential" | "restricted";
type Row = { sender_seq?: number; phone?: string; handle?: string; clock?: string; direction?: Direction; kind?: string; seq: number; day: string; time: string; sender: string; body: string };
type Links = { owner_seq: number | null; links: Record<number, number> };
type Draft = Links & { filed: Filed[]; name: string; rows: Row[]; marks: Record<number, Mark>; revision: number };
type Props = { code: string; id: number | "new"; restrictedLabel: string };
const base = (code: string) => `proceedings/${code}/chats/reviews`;
const url = (code: string, id: Props["id"]) => chatsUrl(code) + "?review=" + id;

type ImportSummary = { id: number; name: string; count: number; first_day?: string; last_day?: string };

function importName(name: string) {
  return name.replace(/\.(txt|zip|json|xml|csv)$/i, "") || name;
}

export function ReviewList({ code, selected }: { code: string; selected: Props["id"] | false }) {
  const list = useQuery({ queryKey: [base(code)], queryFn: () => api<ImportSummary[]>(base(code)) });
  const navigate = useNavigate();
  const [term, search] = useState("");
  const imports = useMemo(() => {
    const counts = new Map<string, number>();
    return [...(list.data ?? [])].reverse().map(item => {
      const name = importName(item.name);
      const ordinal = (counts.get(name) ?? 0) + 1;
      counts.set(name, ordinal);
      return { ...item, display: ordinal === 1 ? name : `${name} (${ordinal})` };
    }).reverse();
  }, [list.data]);
  const entries = imports.filter(item => [item.name, item.display].some(value =>
    value.toLowerCase().includes(term.trim().toLowerCase())));
  const active = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = active.current?.querySelector<HTMLElement>(".is-current");
    if (el && active.current) active.current.scrollTop = el.offsetTop;
  }, [selected, list.data, term]);
  return <div className="chat-side-pad review-list">
    <Button block type="primary" onClick={() => navigate(url(code, "new"))}>Import chat for review</Button>
    <Button block icon={<SearchOutlined />} onClick={() => navigate(acrossUrl(code))}>Search across chats</Button>
    <strong><LockOutlined /> Private imports <span className="muted">{list.data?.length}</span></strong>
    {list.error && <Alert type="error" title={list.error.message} />}
    {(list.data?.length ?? 0) > 4 && <Input prefix={<SearchOutlined />} allowClear value={term}
      placeholder="Find an import" onChange={e => search(e.target.value)} />}
    <div ref={active} className="review-imports">
      {entries.map(item => <RefLink key={item.id} className={selected === item.id ? "is-current" : ""}
        title={item.name} to={url(code, item.id)}>
        <MessageOutlined />
        <span>{item.display}</span>
        <small>{plural(item.count, "message")}{item.first_day && <> · {dayLabel(item.first_day)}
          {item.last_day && item.last_day !== item.first_day && <> – {dayLabel(item.last_day)}</>}</>}</small>
      </RefLink>)}
      {term && !entries.length && <span className="muted">No matching imports.</span>}
    </div>
  </div>;
}

export function ReviewPane({ code, id, restrictedLabel }: Props) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const location = useLocation();
  const files: File[] = location.state?.reviewFiles ?? [];
  const [file, setFile] = useState<File | undefined>(files.length === 1 ? files[0] : undefined);
  const [direct, setDirect] = useState(false);
  const [order, setOrder] = useState("");
  const upload = useMutation({
    mutationFn: () => {
      const body = new FormData();
      body.append("file", file!);
      body.append("order", order);
      return api<{ id: number }>(base(code), { method: "POST", body });
    },
    onSuccess: result => {
      client.invalidateQueries({ queryKey: [base(code)] });
      navigate(url(code, result.id), { replace: true });
    },
  });
  const path = base(code) + "/" + id;
  const draft = useQuery({ queryKey: [path], queryFn: () => api<Draft>(path), enabled: id !== "new" });
  if (id === "new") return <section className="chat-pad">
    <h2>Import a chat for review</h2>
    <p>Review a WhatsApp, SMS, KakaoTalk or Teams transcript. Only you can see this draft on this installation.</p>
    <p>Nothing enters evidence until you choose messages or the full eligible log.</p>
    <Space orientation="vertical" size="middle">
      {files.length > 1 && <Alert type="warning" title="Choose one transcript at a time." />}
      <label>Transcript or ZIP · up to 16 MiB<br />
        <input type="file" onChange={e => setFile(e.target.files?.[0])} /></label>
      {file && <strong>{file.name}</strong>}
      <label>Date order <Select value={order} onChange={setOrder} style={{ width: 190 }}
        options={["Detect", "Day / month / year", "Month / day / year", "Year / month / day"]
          .map((label, i) => ({ label, value: ["", "dmy", "mdy", "ymd"][i] }))} /></label>
      <Button type="primary" disabled={!file} loading={upload.isPending} onClick={() => upload.mutate()}>Import for review</Button>
      {upload.error && <Alert type="error" title={upload.error.message} />}
    </Space>
    <details className="review-original">
      <summary>Original file and folder imports</summary>
      <p>This separate workflow includes the entire original. Private review exclusions do not apply.</p>
      <Button onClick={() => setDirect(true)}>File original chat directly as evidence</Button>
      {direct && <ChatImportModal open proceeding={code} onClose={() => setDirect(false)}
        onImported={(label, proceeding) => navigate(chatUrl(proceeding, label))} />}
    </details>
  </section>;
  if (draft.error) return <Alert type="error" title={draft.error.message} />;
  return draft.data ? <Review key={draft.data.revision} {...{ code, path, restrictedLabel }} draft={draft.data} /> : <Spin />;
}

function Review({ draft, path, code, restrictedLabel }: { draft: Draft; path: string; code: string; restrictedLabel: string }) {
  const location = useLocation();
  const [jump, setJump] = useState(() => Number(new URLSearchParams(location.search).get("msg")));
  const [inContext, setContext] = useState(false);
  const [personTarget, setPersonTarget] = useState<number>();
  const [title, setTitle] = useState("");
  const [dates, showDates] = useState(false);
  const client = useQueryClient();
  const [filed, setFiled] = useState<string>();
  const [mode, setMode] = useState<"open" | "filed" | "remaining" | "ignore" | "protected">("open");
  const [query, setQuery] = useState("");
  const [selected, select] = useState(new Set<number>());
  const [start, setStart] = useState<number>();
  const [from, setFrom] = useState("");
  const [before, setBefore] = useState("");
  const [expanded, expand] = useState(new Set<number>());
  const [page, setPage] = useState(1);
  const labels = { ignore: "Ignored", restricted: restrictedLabel, confidential: "Confidential" };
  const { rows, marks, revision } = draft;
  const senders = useMemo(() => rows.filter(r => r.sender_seq === r.seq).map(r => ({
    key: String(r.seq), name: r.sender, party: draft.links[r.seq], detail: r.phone || r.handle,
  })), [draft.links, rows]);
  const palette = usePalette(code, senders, draft.owner_seq ? String(draft.owner_seq) : undefined);
  const navigate = useNavigate();
  const acrossKey = (key: string) => key.startsWith("p") ? key : `r${path.split("/").at(-1)}-${key.slice(1)}`;
  const [personFilter, filterPerson] = useState<string[]>([]);
  const fixedOwner = useMemo(() => rows.some(r => r.direction === "sent"), [rows]);
  const link = useMutation({
    mutationFn: (body: { sender_seq: number | null; party?: number | null; new_person?: string }) =>
      api<Links>(path + "/people", { method: "PUT", body: JSON.stringify(body) }),
    onSuccess: (result, body) => {
      const seq = body.sender_seq;
      if (seq && draft.links[seq] !== result.links[seq] && personFilter.length) {
        const oldKey = personKey(seq, draft.links[seq]);
        const newKey = personKey(seq, result.links[seq]);
        const keepOld = senders.some(s => Number(s.key) !== seq && personKey(Number(s.key), s.party) === oldKey);
        filterPerson(keys => [...new Set(keys.flatMap(k => k !== oldKey ? [k] : keepOld ? [k, newKey] : [newKey]))]);
        reset();
      }
      client.setQueryData<Draft>([path], current => current && { ...current, ...result });
    },
  });
  const eligible = useMemo(() => rows.filter(r => !marks[r.seq]), [rows, marks]);
  const linked = useMemo(() => reviewIndex(code, draft.filed), [code, draft.filed]);
  const editable = mode !== "ignore" && mode !== "protected";
  const filtered = !inContext && (!!personFilter.length || !!query.trim() || mode !== "open");
  const viewRows = useMemo(() => {
    const term = query.trim().toLowerCase();
    return rows.filter(r => {
      const mark = marks[r.seq];
      if (mode === "ignore" ? mark !== "ignore" :
          mode === "protected" ? mark !== "restricted" && mark !== "confidential" : !!mark) return false;
      if (mode === "filed" && !linked.has(r.seq)) return false;
      if (mode === "remaining" && linked.has(r.seq)) return false;
      if (!term) return true;
      const person = palette.styles.get(String(r.sender_seq))?.person;
      return [r.sender, person, r.time, r.body, r.day].some(s => s?.toLowerCase().includes(term))
        || linked.get(r.seq)?.some(d => d.title.toLowerCase().includes(term) || d.reference?.toLowerCase().includes(term));
    });
  }, [marks, mode, query, rows, linked, palette.styles]);
  const choices = useMemo(() => {
    const counts = new Map<number, number>();
    for (const { sender_seq: id } of viewRows) {
      if (id) counts.set(id, (counts.get(id) ?? 0) + 1);
    }
    return personOptions(senders.map(s => ({
      ...s, id: Number(s.key), style: palette.styles.get(s.key),
      count: counts.get(Number(s.key)) ?? 0, owner: rows[Number(s.key) - 1]?.direction === "sent",
    })));
  }, [viewRows, senders, palette.styles, rows]);
  const matches = useMemo(() => {
    if (!personFilter.length) return viewRows;
    const selectedPeople = new Set(personFilter);
    return viewRows.filter(r => r.sender_seq && selectedPeople.has(personKey(r.sender_seq, draft.links[r.sender_seq])));
  }, [personFilter, viewRows, draft.links]);
  const candidates = inContext ? eligible : matches;
  const { groups, earliest } = useMemo(() => {
    const groups: Row[][] = [];
    for (const r of filtered ? candidates : rows) {
      const last = groups.at(-1);
      if (last && marks[r.seq] && marks[last[0].seq] === marks[r.seq] && !filtered) last.push(r);
      else groups.push([r]);
    }
    const earliest = candidates.reduce((day, row) =>
      row.day && (!day || row.day < day) ? row.day : day, "");
    return { groups, earliest };
  }, [marks, rows, filtered, candidates]);
  const preview = useMutation({
    mutationFn: ({ selection }: { selection: number[]; full: boolean }) =>
      api<{ text: string }>(path, { method: "POST", body: JSON.stringify({ revision, action: "preview", selection }) }),
    onError: () => client.invalidateQueries({ queryKey: [path] }),
    gcTime: 0,
  });
  const change = useMutation({
    mutationFn: ({ action, selection }: { action: Mark | "restore" | "file"; selection: number[] }) =>
      api<{ label?: string }>(path, { method: "POST", body: JSON.stringify({ revision, action, selection, title: action === "file" ? title.trim() : undefined }) }),
    onSuccess: async result => {
      select(new Set());
      setStart(undefined);
      if (result.label) {
        preview.reset();
        setFiled(result.label);
        await client.invalidateQueries();
      } else await client.invalidateQueries({ queryKey: [path] });
    },
    onError: () => client.invalidateQueries({ queryKey: [path] }),
  });
  function file(selection: number[], full = false) {
    const first = rows[selection.reduce((a, b) => Math.min(a, b)) - 1];
    const day = first?.day ? ` · ${dayLabel(first.day)}` : "";
    setTitle(`${importName(draft.name)}${day} · ${plural(selection.length, "message")}`.slice(0, 300));
    change.reset();
    preview.mutate({ selection, full });
  }
  function between(a: number, b: number) {
    select(new Set(candidates.filter(r => r.seq >= Math.min(a, b) && r.seq <= Math.max(a, b)).map(r => r.seq)));
    setStart(undefined);
  }
  function reset() {
    select(new Set());
    setContext(false);
    setJump(0);
    setPage(1);
    setStart(undefined);
  }
  const pageSize = 150;
  const jumped = useRef(false);
  function showMatch(seq: number) {
    jumped.current = false;
    setJump(seq);
    setContext(true);
    showDates(false);
  }
  const clearsSelection = useMemo(() => {
    if (!inContext || (!selected.size && !start)) return false;
    const ids = new Set(matches.map(row => row.seq));
    return !!start || [...selected].some(seq => !ids.has(seq));
  }, [inContext, selected, start, matches]);
  const jumpGroup = jump && !jumped.current ? groups.findIndex(group => group.some(r => r.seq === jump)) : -1;
  useLayoutEffect(() => {
    if (jumpGroup < 0) return;
    const destination = Math.floor(jumpGroup / pageSize) + 1;
    if (page !== destination) { setPage(destination); return; }
    document.querySelector("[data-chat-bookmark=true]")?.scrollIntoView({ block: "center" });
    jumped.current = true;
  }, [jumpGroup, page, inContext, jump]);
  const pending = preview.variables;
  const overlap = useMemo(() => pending?.selection.filter(seq => linked.has(seq)).length ?? 0,
    [pending, linked]);
  const visibleGroups = groups.slice((page - 1) * pageSize, page * pageSize);
  function bubble(r: Row, controls: boolean) {
    const style = palette.styles.get(String(r.sender_seq));
    return <div className="chat-bubble review-bubble" data-side={messageSide(r, style?.owner)} data-colour={style?.colour} key={r.seq}>
      <header title={`Message #${r.seq}`}>
        {controls && <Checkbox aria-label={`Select message ${r.seq}`} checked={selected.has(r.seq)} onChange={e => {
          const next = new Set(selected);
          if (e.target.checked) next.add(r.seq); else next.delete(r.seq);
          select(next);
        }} />}
        <strong>{matchedText(r.sender, query) || (r.kind === "system" ? "System" : "No sender")}</strong>
        {style?.person && style.person !== r.sender && <span>· {matchedText(style.person, query)}</span>}
        <MessageLinks code={code} seq={r.seq} style={style} links={linked.get(r.seq)} />
        <time title={r.time}>{controls && r.day ? r.clock || r.time : r.time}</time>
      </header>
      <div className="chat-text" dir="auto">{matchedText(r.body, query)}</div>
      <footer>
        {marks[r.seq] && labels[marks[r.seq]]}
        {controls && filtered && editable && <Button type="link" size="small"
          onClick={() => showMatch(r.seq)}>Show in chat</Button>}
        {controls && <Button className="review-start" type="link" size="small" onClick={() => {
          if (start) between(start, r.seq);
          else { select(new Set()); setStart(r.seq); }
        }}>{start === r.seq ? "Start line" : start ? "Finish" : "Start here"}</Button>}
      </footer>
    </div>;
  }
  return <section className="review-pane">
    {personTarget && <LinkSender palette={palette} senderKey={String(personTarget)}
      count={rows.filter(r => r.sender_seq === personTarget).length} onClose={() => setPersonTarget(undefined)}
      onSave={(party, new_person) => link.mutateAsync({ sender_seq: personTarget, party, new_person })} />}
    {pending && <Modal open width={760} title={pending.full ? "Preview full eligible log" : "Preview selected messages"}
      okText="Add to evidence" okButtonProps={{ disabled: !title.trim() || !preview.data || change.isError }}
      confirmLoading={change.isPending} cancelButtonProps={{ disabled: change.isPending }}
      onCancel={() => { if (!change.isPending) preview.reset(); }}
      onOk={() => change.mutate({ action: "file", selection: pending.selection })}>
      <label>Evidence name
        <Input maxLength={300} value={title} disabled={change.isPending} onChange={e => setTitle(e.target.value)} />
      </label>
      <p>Evidence details will link back to this section of your private chat.</p>
      <strong>{pending.selection.length} of {rows.length} messages · {rows.length - eligible.length} blocked
        {!pending.full && ` · ${eligible.length - pending.selection.length} unselected`}</strong>
      {overlap > 0 && <Alert showIcon type="warning"
        title={`${plural(overlap, "message")} already in evidence. Filing again creates a separate transcript.`} />}
      {pending.full && query && <Alert showIcon type="warning"
        title="The full log includes eligible messages outside your search." />}
      {preview.isPending && <Spin />}
      {preview.error && <Alert type="error" title={preview.error.message} />}
      {change.error && <Alert type="error" title={change.error.message} />}
      {preview.data && <pre className="review-preview" tabIndex={0}>{preview.data.text}</pre>}
      <p>Only this text will be filed. Attachments and the original stay out. Later changes cannot remove filed text.</p>
    </Modal>}
    <div className="chat-pad review-tools">
      <div className="review-heading">
        <div className="review-name">
          <strong title={draft.name}>{importName(draft.name)}</strong>
          <span>{eligible.length} of {rows.length} eligible · {linked.size} in evidence</span>
        </div>
        <RecordLinks code={code} source={`review:${path.split("/").at(-1)}`} name="Linked records for this import" links={[
          ...draft.filed.map(e => evidenceLink(code, e.label, e.title)),
          ...[...palette.styles.values()].flatMap(s => s.partyId && s.person ? [personLink(code, s.partyId, s.person)] : []),
        ]} />
        <PeopleColours palette={palette} busy={link.isPending} error={link.error}
          ownerHint={fixedOwner ? "Direction comes from the export." : undefined}
          onOwner={fixedOwner ? undefined : key => link.mutate({ sender_seq: key ? Number(key) : null })}
          onLink={(key, party) => link.mutate({ sender_seq: Number(key), party })} />
        {!inContext && !personFilter.length && mode === "open" && !selected.size && !start && <Button size="small" disabled={!eligible.length || change.isPending}
          onClick={() => file(eligible.map(r => r.seq), true)}>Add full eligible log ({eligible.length})</Button>}
      </div>
      {!inContext && <div className="review-filters">
        <Select aria-label="Message view" value={mode} onChange={m => { setMode(m); setQuery(""); reset(); }}
          options={[{ value: "open", label: "Conversation" }, { value: "filed", label: "In evidence" },
            { value: "remaining", label: "Not yet filed" }, { value: "ignore", label: "Ignored" },
            { value: "protected", label: "Confidential" }]} />
        <PersonFilter options={choices} value={personFilter} onChange={key => { filterPerson(key); reset(); }} />
        <Input prefix={<SearchOutlined />} allowClear disabled={change.isPending} placeholder="Search this view"
          value={query} onChange={e => { setQuery(e.target.value); reset(); }} />
        <Button aria-label="Select by date" icon={<CalendarOutlined />} aria-expanded={dates} onClick={() => showDates(!dates)}>Select by date</Button>
      </div>}
      {inContext && <ReviewMatches count={matches.length} position={matches.findIndex(r => r.seq === jump)}
        move={index => showMatch(matches[index].seq)} clearsSelection={clearsSelection}
        back={() => {
          if (clearsSelection) { select(new Set()); setStart(undefined); }
          jumped.current = false;
          setContext(false);
          if (!matches.some(r => r.seq === jump)) { setJump(0); setPage(1); }
        }} />}
      {filtered && <div className="review-match">
        <span role="status">{plural(candidates.length, "message")}</span>
        {!!personFilter.length && <Button type="link" size="small"
          onClick={() => navigate(acrossUrl(code, personFilter.map(acrossKey)))}>Find across chats</Button>}
        {personFilter.length > 1 && <span className="chat-filter-names">{personNames(choices, personFilter)}</span>}
        {!!candidates.length && <Button size="small" type="link" onClick={() => {
          setStart(undefined);
          select(new Set(candidates.map(r => r.seq)));
        }}>Select all matches</Button>}
      </div>}
      {dates && <Space wrap>
        <label>From <input type="date" value={from} onChange={e => setFrom(e.target.value)} /></label>
        <label>Before <input type="date" value={before} onChange={e => setBefore(e.target.value)} /></label>
        <Button disabled={(!from && !before) || (!!from && !!before && from >= before)}
          onClick={() => {
            setStart(undefined);
            showDates(false);
            select(new Set(candidates.filter(r => r.day && (!from || r.day >= from) && (!before || r.day < before)).map(r => r.seq)));
          }}>
          Select matching dates</Button>
      </Space>}
      {(selected.size > 0 || start != null) && <Space wrap size="small">
        <strong>{selected.size} selected</strong>
        {selected.size > 0 && (editable ? <>
          {(["ignore", "confidential", "restricted"] as const).map(action =>
            <Button key={action} disabled={!selected.size || change.isPending}
              onClick={() => change.mutate({ action, selection: [...selected] })}>
              {action === "ignore" ? "Ignore" : labels[action]}</Button>)}
          <Button type="primary" disabled={!selected.size || change.isPending} onClick={() => file([...selected])}>Add selection to evidence</Button>
        </> : <Button disabled={!selected.size || change.isPending}
          onClick={() => change.mutate({ action: "restore", selection: [...selected] })}>Restore selection</Button>)}
        <Button type="text" onClick={() => { select(new Set()); setStart(undefined); }}>Clear selection</Button>
      </Space>}
      {start && <span className="muted chat-small">Start at #{start}. Choose Finish to select through another message in this view.</span>}
      {filed && <Alert type="success" closable title={<>
        Transcript added to evidence · <RefLink to={evidenceUrl(code, filed)}>Open {filed}</RefLink>
      </>} onClose={() => setFiled(undefined)} />}
      {change.error && <Alert type="error" title={change.error.message} />}
    </div>
    <div key={page + mode + query + inContext} className="review-scroll" data-selecting={!!start || !!selected.size} data-filtered={filtered} onMouseUp={e => {
      const sel = window.getSelection();
      if (!sel || sel.isCollapsed || !sel.rangeCount) return;
      const range = sel.getRangeAt(0);
      const ids = Array.from(e.currentTarget.querySelectorAll<HTMLElement>("[data-review]"))
        .filter(el => range.intersectsNode(el)).map(el => Number(el.dataset.review));
      if (ids.length) { setStart(undefined); select(new Set(ids)); }
    }}>
      {!groups.length && <p className="chat-pad muted">{query ? "No matches in this view." : "No messages in this view."}</p>}
      {visibleGroups.map((group, index) => {
        const { seq } = group[0];
        const mark = marks[seq];
        if (!filtered && mark) return <div key={seq} data-chat-bookmark={group.some(r => r.seq === jump)} className="chat-pad review-gap">
          {labels[mark]} · {plural(group.length, "message")}
          {mark === "ignore" && <>
            <Button type="link" onClick={() => {
              const next = new Set(expanded);
              if (next.has(seq)) next.delete(seq); else next.add(seq);
              expand(next);
            }}>{expanded.has(seq) ? "Collapse" : "Expand"}</Button>
            <Button size="small" disabled={change.isPending} onClick={() => change.mutate({
              action: "restore", selection: group.map(r => r.seq),
            })}>Restore section</Button>
            {expanded.has(seq) && group.map(r => bubble(r, false))}
          </>}
        </div>;
        const r = group[0];
        const previous = visibleGroups[index - 1]?.[0];
        const newDay = r.day && (!previous || previous.day !== r.day || (!filtered && marks[previous.seq]));
        return <Fragment key={seq}>
          {newDay && <div className="chat-day">
            <span>{dayLabel(r.day)}</span>
            {earliest && earliest < r.day && <Button size="small" type="link" aria-label={`Select before ${r.day}`} onClick={() => {
              setBefore(r.day);
              setFrom("");
              setStart(undefined);
              select(new Set(candidates.filter(item => item.day && item.day < r.day).map(item => item.seq)));
            }}>Select earlier</Button>}
          </div>}
          <article data-review={seq} data-chat-bookmark={jump === seq} data-selected={selected.has(seq)} data-break={start === seq}>
            <ContextMenu label={`Actions for message ${seq}`} className="review-menu" items={() => [
              ...(editable ? [{ key: "file", label: "Add to evidence",
                onSelect: () => file(selected.has(seq) ? [...selected] : [seq]) }] : []),
              ...(editable ? (["ignore", "confidential", "restricted"] as const).map(action => ({
                key: action, label: action === "ignore" ? "Ignore" : labels[action],
                onSelect: () => change.mutate({ action, selection: selected.has(seq) ? [...selected] : [seq] }),
              })) : [{ key: "restore", label: "Restore to conversation",
                onSelect: () => change.mutate({ action: "restore", selection: selected.has(seq) ? [...selected] : [seq] }) }]),
              ...(r.sender_seq ? [{ key: "across", label: "Find this person across chats",
                onSelect: () => {
                  navigate(acrossUrl(code, [acrossKey(personKey(r.sender_seq!, draft.links[r.sender_seq!]))]));
                } }, { key: "filter-person", label: "Filter by this person",
                onSelect: () => {
                  filterPerson([personKey(r.sender_seq!, draft.links[r.sender_seq!])]);
                  setQuery("");
                  reset();
                } }, { key: "person", label: "Link as a person",
                onSelect: () => setPersonTarget(r.sender_seq) }] : []),
            ]}>
              {bubble(r, true)}
            </ContextMenu>
          </article>
        </Fragment>;
      })}
    </div>
    <Pagination className="chat-side-pad" hideOnSinglePage size="small" showSizeChanger={false}
      current={page} pageSize={pageSize} total={groups.length} onChange={setPage} />
  </section>;
}
