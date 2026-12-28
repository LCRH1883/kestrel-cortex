import { CalendarOutlined, CloseOutlined, ColumnWidthOutlined, FileAddOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Input, Pagination, Spin } from "antd";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatTimelineUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { RecordLinks, evidenceLink, personLink } from "../links/RecordLinks";
import { acrossUrl } from "./AcrossChats";
import { refreshAfterSections } from "./ChatIndex";
import { tickable, withTicked } from "./confidentialPick";
import { dayLabel, plural } from "./format";
import { LinkSender } from "./LinkSender";
import { reviewIndex } from "./MessageLinks";
import { PeopleBar } from "./PeopleBar";
import { PeopleColours, usePalette } from "./PeopleColours";
import { PersonFilter, personKey, personNames, personOptions } from "./PersonFilter";
import { importName, privateLabel, reviewsPath, useReviewImports } from "./privateColumns";
import { FilingPreview, NameSection } from "./ReviewDialogs";
import { labels, verbs, type Draft, type Links, type Mark, type Outgoing, type Row, type Section } from "./reviewDraft";
import { ReviewMatches } from "./ReviewMatches";
import { ReviewMessage } from "./ReviewMessage";
import "./review.css";

const PAGE_SIZE = 150;

/** A private import, read message by message to choose what becomes evidence. */
export function ReviewPane({ code, id }: { code: string; id: number }) {
  const path = reviewsPath(code) + "/" + id;
  const draft = useQuery({ queryKey: [path], queryFn: () => api<Draft>(path) });
  if (draft.error) return <Alert className="chat-pad" type="error" title={draft.error.message} />;
  return draft.data ? <Review key={draft.data.revision} {...{ code, path }} draft={draft.data} /> : <Spin className="chat-pad" />;
}

function Review({ draft, path, code }: { draft: Draft; path: string; code: string }) {
  const location = useLocation();
  const [jump, setJump] = useState(() => Number(new URLSearchParams(location.search).get("msg")));
  const [inContext, setContext] = useState(false);
  const [personTarget, setPersonTarget] = useState<number>();
  const [title, setTitle] = useState("");
  const [dates, showDates] = useState(false);
  const [finding, setFinding] = useState(false);
  const client = useQueryClient();
  const [filed, setFiled] = useState<string>();
  const [mode, setMode] = useListSetting<"open" | "filed" | "remaining" | "ignore" | "protected">(`review:${path}:mode`, "open");
  const [query, setQuery] = useListSetting(`review:${path}:query`, "");
  const [selected, select] = useState(new Set<number>());
  const [start, setStart] = useState<number>();
  const [from, setFrom] = useState("");
  const [before, setBefore] = useState("");
  const [expanded, expand] = useState(new Set<number>());
  const [page, setPage] = useState(1);
  const { rows, marks, revision } = draft;
  // Each marked message is in one named section.
  const sectionOf = useMemo(() => {
    const out = new Map<number, Section>();
    for (const s of draft.sections ?? []) for (const [a, b] of s.ranges) for (let seq = a; seq <= b; seq++) out.set(seq, s);
    return out;
  }, [draft.sections]);
  const [naming, setNaming] = useState<{ action: Mark; selection: number[] }>();
  const askName = (action: Mark, selection: number[]) => setNaming({ action, selection });
  const senders = useMemo(() => rows.filter(r => r.sender_seq === r.seq).map(r => ({
    key: String(r.seq), name: r.sender, party: draft.links[r.seq], detail: r.phone || r.handle,
  })), [draft.links, rows]);
  const palette = usePalette(code, senders, draft.owner_seq ? String(draft.owner_seq) : undefined);
  const navigate = useNavigate();
  const reviewId = Number(path.split("/").at(-1));
  const acrossKey = (key: string) => key.startsWith("p") ? key : `r${reviewId}-${key.slice(1)}`;
  const imports = useReviewImports(code).data;
  // Side by side: this import first, then up to three of your other imports.
  const sideBySide = (seq?: number) => navigate(chatTimelineUrl(code, {
    sources: [privateLabel(reviewId), ...(imports ?? []).filter(i => i.id !== reviewId).slice(0, 3).map(i => privateLabel(i.id))],
    msg: seq != null ? `0:${seq}` : null,
  }));
  const [personFilter, filterPerson] = useListSetting<string[]>(`review:${path}:personFilter`, []);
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
          mode === "protected" ? mark !== "confidential" : !!mark) return false;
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
      if (last && marks[r.seq] && sectionOf.get(last[0].seq) === sectionOf.get(r.seq) && marks[last[0].seq] === marks[r.seq] && !filtered) last.push(r);
      else groups.push([r]);
    }
    const earliest = candidates.reduce((day, row) =>
      row.day && (!day || row.day < day) ? row.day : day, "");
    return { groups, earliest };
  }, [marks, rows, filtered, candidates, sectionOf]);
  // What goes to the server: the chosen messages plus those of each ticked Confidential section in the stretch.
  const outgoing = ({ selection, full, include }: Outgoing) => ({
    selection: withTicked(selection, tickable(draft.sections ?? [], selection, full), include), include,
  });
  const preview = useMutation({
    mutationFn: (pick: Outgoing) =>
      api<{ text: string; confidential?: number }>(path, { method: "POST", body: JSON.stringify({ revision, action: "preview", ...outgoing(pick) }) }),
    onError: () => client.invalidateQueries({ queryKey: [path] }),
    gcTime: 0,
  });
  const change = useMutation({
    mutationFn: ({ action, selection, name, include }: { action: Mark | "restore" | "file"; selection: number[]; name?: string; include?: number[] }) =>
      api<{ label?: string }>(path, { method: "POST", body: JSON.stringify({ revision, action, selection, name, include, title: action === "file" ? title.trim() : undefined }) }),
    onSuccess: async result => {
      select(new Set());
      setStart(undefined);
      if (result.label) {
        preview.reset();
        setFiled(result.label);
        await client.invalidateQueries();
      } else await refreshAfterSections(client, code);
    },
    onError: () => client.invalidateQueries({ queryKey: [path] }),
  });
  const autoTitle = (selection: number[], count: number) => {
    const first = rows[selection.reduce((a, b) => Math.min(a, b)) - 1];
    const day = first?.day ? ` · ${dayLabel(first.day)}` : "";
    return `${importName(draft.name)}${day} · ${plural(count, "message")}`.slice(0, 300);
  };
  function file(selection: number[], full = false) {
    setTitle(autoTitle(selection, selection.length));
    change.reset();
    preview.mutate({ selection, full, include: [] });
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
    const destination = Math.floor(jumpGroup / PAGE_SIZE) + 1;
    if (page !== destination) { setPage(destination); return; }
    document.querySelector("[data-chat-bookmark=true]")?.scrollIntoView({ block: "center" });
    jumped.current = true;
  }, [jumpGroup, page, inContext, jump]);
  const pending = preview.variables;
  const ticks = useMemo(() => pending ? tickable(draft.sections ?? [], pending.selection, pending.full) : [],
    [pending, draft.sections]);
  // Counted from what is sent, so a Confidential message already in the selection is never counted twice.
  const sent = pending ? outgoing(pending).selection : [];
  const ticked = sent.filter(seq => marks[seq] === "confidential").length;
  const chosen = sent.length - ticked;
  function tick(id: number, on: boolean) {
    if (!pending) return;
    const include = on ? [...pending.include, id] : pending.include.filter(i => i !== id);
    const count = (p: { include: number[] }) => outgoing({ ...pending, include: p.include }).selection.length;
    // The name made for you follows the ticks; a name you typed stays.
    if (title === autoTitle(pending.selection, count(pending))) setTitle(autoTitle(pending.selection, count({ include })));
    change.reset();
    preview.mutate({ ...pending, include });
  }
  const overlap = useMemo(() => pending?.selection.filter(seq => linked.has(seq)).length ?? 0,
    [pending, linked]);
  const visibleGroups = groups.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const searching = finding || !!personFilter.length || !!query;
  const pickOne = (seq: number, on: boolean) => {
    const next = new Set(selected);
    if (on) next.add(seq); else next.delete(seq);
    select(next);
  };
  const message = (r: Row, controls: boolean) => <ReviewMessage key={r.seq} code={code} row={r} query={query}
    style={palette.styles.get(String(r.sender_seq))} links={linked.get(r.seq)} mark={marks[r.seq]}
    pick={controls ? { checked: selected.has(r.seq), onChange: on => pickOne(r.seq, on) } : undefined}
    onShow={controls && filtered && editable ? () => showMatch(r.seq) : undefined}
    start={controls ? { from: start, onClick: () => {
      if (start) between(start, r.seq);
      else { select(new Set()); setStart(r.seq); }
    } } : undefined} />;
  return <section className="review-pane">
    {naming && <NameSection action={naming.action} count={naming.selection.length} busy={change.isPending} onClose={() => setNaming(undefined)}
      onSave={name => change.mutate({ ...naming, name }, { onSuccess: () => setNaming(undefined) })} />}
    {personTarget && <LinkSender palette={palette} senderKey={String(personTarget)}
      count={rows.filter(r => r.sender_seq === personTarget).length} onClose={() => setPersonTarget(undefined)}
      onSave={(party, new_person) => link.mutateAsync({ sender_seq: personTarget, party, new_person })} />}
    {pending && <FilingPreview pending={pending} title={title} setTitle={setTitle} ticks={ticks} onTick={tick} overlap={overlap}
      summary={`${sent.length} of ${rows.length} messages · ${rows.length - eligible.length - ticked} blocked${
        pending.full ? "" : ` · ${eligible.length - chosen} unselected`}${ticked > 0 ? ` · ${plural(ticked, "Confidential message")} ticked in` : ""}`}
      searching={!!query} preview={preview} saving={change.isPending} saveError={change.error}
      onSave={() => change.mutate({ action: "file", ...outgoing(pending) })} onClose={() => preview.reset()} />}
    <Toolbar>
      <h2 className="chat-title" title={draft.name}>{importName(draft.name)}</h2>
      <span className="muted num chat-small chat-covers" title="Messages that can become evidence">{eligible.length} of {rows.length} eligible · {linked.size} in evidence</span>
      <RecordLinks code={code} source={`review:${reviewId}`} name="Linked records for this import" links={[
        ...draft.filed.map(e => evidenceLink(code, e.label, e.title)),
        ...[...palette.styles.values()].flatMap(s => s.partyId && s.person ? [personLink(code, s.partyId, s.person)] : []),
      ]} />
      <span className="toolbar-spacer" />
      {!inContext && <>
        <PickMenu label="Message view" hideLabel value={mode} onChange={m => { setMode(m); setQuery(""); reset(); }}
          options={[{ value: "open", label: "Conversation" }, { value: "filed", label: "In evidence" },
            { value: "remaining", label: "Not yet filed" }, { value: "ignore", label: "Ignored" },
            { value: "protected", label: "Confidential" }]} />
        <Button type="text" aria-label="Select by date" title="Select by date" icon={<CalendarOutlined />} aria-expanded={dates} onClick={() => showDates(!dates)} />
        <Button type="text" aria-label="Search this chat" title="Search this chat" icon={<SearchOutlined />}
          aria-expanded={searching} disabled={!!query || !!personFilter.length} onClick={() => setFinding(!finding)} />
      </>}
      <MoreMenu label="More actions for this import" items={[
        { key: "side", label: "View side by side", icon: <ColumnWidthOutlined />,
          onSelect: () => sideBySide(visibleGroups.flat().find(r => r.day && r.clock)?.seq) },
        { key: "all", label: `Add full eligible log (${eligible.length})`, icon: <FileAddOutlined />,
          disabled: inContext || !!personFilter.length || mode !== "open" || !!selected.size || !!start || !eligible.length || change.isPending,
          reason: eligible.length ? "Show the whole conversation and clear the selection first" : "No message can be filed",
          onSelect: () => file(eligible.map(r => r.seq), true) },
      ]} />
    </Toolbar>
    {!inContext && searching && <div className="chat-findbar"><div className="chat-find">
      <Input size="small" prefix={<SearchOutlined />} allowClear autoFocus={finding} disabled={change.isPending} placeholder="Search this view"
        value={query} onChange={e => { setQuery(e.target.value); setFinding(true); reset(); }} />
      <PersonFilter options={choices} value={personFilter} onChange={key => { filterPerson(key); reset(); }} />
    </div></div>}
    {!inContext && dates && <div className="chat-findbar review-dates">
      <label>From <input type="date" value={from} onChange={e => setFrom(e.target.value)} /></label>
      <label>Before <input type="date" value={before} onChange={e => setBefore(e.target.value)} /></label>
      <Button size="small" disabled={(!from && !before) || (!!from && !!before && from >= before)}
        onClick={() => {
          setStart(undefined);
          showDates(false);
          select(new Set(candidates.filter(r => r.day && (!from || r.day >= from) && (!before || r.day < before)).map(r => r.seq)));
        }}>Select matching dates</Button>
    </div>}
    {!inContext && <PeopleBar people={choices} value={personFilter} onChange={keys => { filterPerson(keys); reset(); }}>
      <PeopleColours palette={palette} busy={link.isPending} error={link.error}
        ownerHint={fixedOwner ? "Direction comes from the export." : undefined}
        onOwner={fixedOwner ? undefined : key => link.mutate({ sender_seq: key ? Number(key) : null })}
        onLink={(key, party, new_person) => link.mutateAsync({ sender_seq: Number(key), party, new_person })} />
    </PeopleBar>}
    {inContext && <ReviewMatches count={matches.length} position={matches.findIndex(r => r.seq === jump)}
      move={index => showMatch(matches[index].seq)} clearsSelection={clearsSelection}
      back={() => {
        if (clearsSelection) { select(new Set()); setStart(undefined); }
        jumped.current = false;
        setContext(false);
        if (!matches.some(r => r.seq === jump)) { setJump(0); setPage(1); }
      }} />}
    {filtered && <div className="chat-filterbar">
      <span role="status">{plural(candidates.length, "message")}</span>
      {personFilter.length > 1 && <span className="chat-filter-names">{personNames(choices, personFilter)}</span>}
      {!!candidates.length && <Button size="small" type="link" onClick={() => {
        setStart(undefined);
        select(new Set(candidates.map(r => r.seq)));
      }}>Select all matches</Button>}
      {!!personFilter.length && <Button type="link" size="small"
        onClick={() => navigate(acrossUrl(code, personFilter.map(acrossKey)))}>Find across chats</Button>}
    </div>}
    {filed && <Alert banner type="success" closable title={<>
      Transcript added to evidence · <RefLink to={evidenceUrl(code, filed)}>Open {filed}</RefLink>
    </>} onClose={() => setFiled(undefined)} />}
    {change.error && <Alert banner type="error" title={change.error.message} />}
    <div className="chat-stage">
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
        if (!filtered && mark) return <div key={seq} data-chat-bookmark={group.some(r => r.seq === jump)} className="review-gap">
          <strong>{labels[mark]}</strong>{sectionOf.get(seq)?.name ? <> · {sectionOf.get(seq)!.name}</> : null} · {plural(group.length, "message")}
          {mark === "ignore" && <>
            <Button type="link" onClick={() => {
              const next = new Set(expanded);
              if (next.has(seq)) next.delete(seq); else next.add(seq);
              expand(next);
            }}>{expanded.has(seq) ? "Collapse" : "Expand"}</Button>
            <Button size="small" disabled={change.isPending} onClick={() => change.mutate({
              action: "restore", selection: group.map(r => r.seq),
            })}>Restore section</Button>
            {expanded.has(seq) && group.map(r => message(r, false))}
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
              ...(editable ? (["ignore", "confidential"] as const).map(action => ({
                key: action, label: verbs[action],
                onSelect: () => askName(action, selected.has(seq) ? [...selected] : [seq]),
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
              { type: "divider" as const },
              { key: "side", label: "Open in side-by-side timeline", icon: <ColumnWidthOutlined />,
                disabled: !r.day || !r.clock, reason: "This message has no readable time",
                onSelect: () => sideBySide(seq) },
            ]}>
              {message(r, true)}
            </ContextMenu>
          </article>
        </Fragment>;
      })}
    </div>
    {(selected.size > 0 || start != null) && <div className="bulk-bar chat-rangebar" role="group" aria-label="Selected messages">
      {start != null ? <span>Start at #{start}. Choose Finish on another message.</span> : <b>{selected.size} selected</b>}
      {selected.size > 0 && (editable ? <>
        <Button size="small" type="text" icon={<FileAddOutlined />} disabled={change.isPending} onClick={() => file([...selected])}>Add selection to evidence</Button>
        {(["ignore", "confidential"] as const).map(action =>
          <Button key={action} size="small" type="text" disabled={change.isPending}
            onClick={() => askName(action, [...selected])}>{verbs[action]}</Button>)}
      </> : <Button size="small" type="text" disabled={change.isPending}
        onClick={() => change.mutate({ action: "restore", selection: [...selected] })}>Restore selection</Button>)}
      <Button size="small" type="text" icon={<CloseOutlined />} aria-label="Clear selection" title="Clear selection" onClick={() => { select(new Set()); setStart(undefined); }} />
    </div>}
    </div>
    <Pagination className="chat-side-pad" hideOnSinglePage size="small" showSizeChanger={false}
      current={page} pageSize={PAGE_SIZE} total={groups.length} onChange={setPage} />
  </section>;
}