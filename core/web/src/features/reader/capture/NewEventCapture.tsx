import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Select, Switch } from "antd";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import { anchorWhere, type Anchor } from "@caseorg/viewers/pdf/types";
import { DateField } from "../../chronology/EventForms";
import { createEvent, PRECISIONS, toIsoDate, type Precision } from "../../chronology/types";
import { captureApi, lastIssue, rememberIssue, type FoundDate } from "./api";
import { thingsApi } from "../../things/api";
import {
  ignoreKey, linkedPeople, linkedThings, linkSuggestions, mentioned, mentionKey, plainWording, type MentionOption,
} from "./mentions";
import { LinkedChips, LinkSuggestions, MentionWording } from "./MentionWording";

export const passageSource = (a: Anchor) => `${a.label} v${a.version} · ${anchorWhere(a)}`;
export const passageQuote = (a: Anchor) => a.quote || a.description || "";

/** The New event form: wording, date and people filled in from the first passage, every passage one account. */
export function NewEventCapture({ code, passages, claim, onDone, onCancel, passageList }: {
  code: string;
  passages: Anchor[];
  claim?: string;
  onDone: () => void;
  onCancel: () => void;
  passageList: ReactNode;
}) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { message } = AntApp.useApp();
  const first = passages[0];
  const quote = passageQuote(first);
  const [own, setOwn] = useState(false);
  const [wording, setWording] = useState(quote);
  const [precision, setPrecision] = useState<Precision>("unknown");
  const [start, setStart] = useState("");
  const [found, setFound] = useState<FoundDate | null>(null);
  const [claimId, setClaimId] = useState<string | undefined>(claim ?? lastIssue(code));
  const [picked, setPicked] = useState<MentionOption[]>([]);
  const [unlinked, setUnlinked] = useState<string[]>([]);
  const [ignored, setIgnored] = useState<string[]>([]);

  const claims = useQuery({ queryKey: ["claims", code], queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`) });
  const people = useQuery({ queryKey: ["capture-people", code], queryFn: () => captureApi.people(code), staleTime: 60_000 });
  const prefill = useQuery({
    queryKey: ["capture-prefill", code, first.id],
    queryFn: () => captureApi.prefill(code, quote),
    staleTime: Infinity,
  });
  const things = useQuery({ queryKey: ["things", code], queryFn: () => thingsApi.list(code), staleTime: 60_000 });
  const options = useMemo<MentionOption[]>(() => [
    ...(people.data ?? []),
    ...(things.data?.things ?? []).map((t) => ({
      kind: "thing", id: t.id, name: t.name, short_name: t.short_name || undefined, thing_kind: t.kind,
    })),
  ], [people.data, things.data]);
  // A remembered issue from another case, or one since removed, is not offered.
  const issue = claims.data?.some((c) => c.local_id === claimId) ? claimId : undefined;

  // The first date the passage gives becomes the starting date, once; the person checks it.
  useEffect(() => {
    const d = prefill.data?.dates[0];
    if (!d) return;
    setFound(d);
    setPrecision(d.precision);
    setStart(d.precision === "month" ? d.date.slice(0, 7) : d.date);
  }, [prefill.data]);

  const linked = useMemo(() => {
    const all = new Map<string, MentionOption>();
    for (const o of [...picked, ...(own ? mentioned(wording, options) : [])]) all.set(mentionKey(o), o);
    return [...all.values()].filter((o) => !unlinked.includes(mentionKey(o)));
  }, [picked, own, wording, options, unlinked]);
  const suggestions = linkSuggestions([...(prefill.data?.names ?? []), ...(prefill.data?.things ?? [])], linked, ignored);

  const link = (o: MentionOption) => {
    setUnlinked((u) => u.filter((k) => k !== mentionKey(o)));
    setPicked((p) => (p.some((x) => mentionKey(x) === mentionKey(o)) ? p : [...p, o]));
  };
  const unlink = (o: MentionOption) => {
    setPicked((p) => p.filter((x) => mentionKey(x) !== mentionKey(o)));
    setUnlinked((u) => [...u, mentionKey(o)]);
  };

  const description = own ? plainWording(wording, options).trim() : quote.trim();
  const save = useMutation({
    mutationFn: () => {
      const [head, ...rest] = passages.map((a) => ({
        anchor_id: a.id, source_text: passageSource(a), wording: passageQuote(a).slice(0, 10000),
      }));
      return createEvent(code, {
        description: description.slice(0, 5000),
        kind: "core",
        precision,
        date_start: toIsoDate(start, precision),
        date_end: null,
        date_text: found && precision !== "unknown" ? found.written.slice(0, 200) : "",
        source: head,
        more_sources: rest,
        people: linkedPeople(linked),
        things: linkedThings(linked),
        ...(issue ? { claim: issue, claim_role: "core" } : {}),
      });
    },
    onSuccess: (event) => {
      rememberIssue(code, issue);
      void qc.invalidateQueries({ queryKey: ["chronology", code] });
      void qc.invalidateQueries({ queryKey: ["brief", code] });
      for (const a of passages) void qc.invalidateQueries({ queryKey: ["comments", code, a.label, a.version] });
      message.success({
        content: (
          <span>
            Event saved with {passages.length} {passages.length === 1 ? "passage" : "passages"}.{" "}
            <a onClick={() => navigate(chronologyEventUrl(code, event.id))}>Open in chronology</a>
          </span>
        ),
      });
      onDone();
    },
    onError: (e: Error) => message.error(e.message),
  });
  const disabled = !description || (precision !== "unknown" && !start);

  return (
    <form className="capture-form" onSubmit={(e) => { e.preventDefault(); if (!disabled) save.mutate(); }}>
      <div className="capture-field">
        <label htmlFor="capture-wording">Wording</label>
        {own ? (
          <MentionWording id="capture-wording" value={wording} onChange={setWording} options={options} onPick={link} />
        ) : (
          <div id="capture-wording" className="quote capture-quote" aria-label="Wording (the quote)">{quote}</div>
        )}
        <label className="capture-switch">
          <Switch size="small" checked={own} onChange={setOwn} aria-label="Use my own wording" />
          <span>Use my own wording <span className="muted">· the quote is kept as the source text</span></span>
        </label>
      </div>
      <LinkSuggestions found={suggestions} options={options} onLink={link}
        onIgnore={(w) => setIgnored((i) => [...i, ignoreKey(w)])} />
      <div className="capture-field">
        <label htmlFor="capture-precision">Date</label>
        <div className="capture-row">
          <Select id="capture-precision" size="small" value={precision} onChange={setPrecision} options={PRECISIONS}
            style={{ width: 100 }} aria-label="Date precision" />
          <DateField precision={precision} value={start} onChange={setStart} label="Date" />
        </div>
        <DateHint found={found} precision={precision} onReading={(r) => { setPrecision("day"); setStart(r); }} />
      </div>
      {passageList}
      <div className="capture-field">
        <label htmlFor="capture-issue">Issue</label>
        <Select id="capture-issue" size="small" allowClear showSearch optionFilterProp="label" placeholder="Allegation (optional)"
          value={issue} onChange={setClaimId} loading={claims.isPending}
          options={(claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))} />
      </div>
      <div className="capture-field">
        <label>People, places and things</label>
        <LinkedChips code={code} linked={linked} people={people.data ?? []} onUnlink={unlink} />
      </div>
      <div className="capture-actions">
        <Button onClick={onCancel}>Cancel</Button>
        <Button type="primary" htmlType="submit" disabled={disabled} loading={save.isPending}>Save event</Button>
      </div>
    </form>
  );
}

function DateHint({ found, precision, onReading }: {
  found: FoundDate | null; precision: Precision; onReading: (r: string) => void;
}) {
  if (!found) return <div className="muted capture-hint">No date found in the text.</div>;
  if (!found.date) {
    return (
      <div className="capture-hint">
        <StatusChip tone="warn">No year</StatusChip> From the text: “{found.written}”. Add the year.
      </div>
    );
  }
  const others = found.readings.filter((r) => r.length === 10 && r !== found.date);
  return (
    <div className="capture-hint">
      <StatusChip tone="ok">From the text</StatusChip> “{found.written}”. Please check.
      {found.ambiguous && precision === "day" && others.length > 0 && (
        <span> It could also be{" "}
          {others.map((r) => <Button key={r} size="small" type="link" onClick={() => onReading(r)}>{r}</Button>)}
        </span>
      )}
    </div>
  );
}
