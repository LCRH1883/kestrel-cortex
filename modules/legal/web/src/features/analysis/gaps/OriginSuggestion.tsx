import { CheckOutlined, QuestionCircleOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Skeleton } from "antd";
import { useEffect, useRef, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import type { OriginCandidate, OriginPassage } from "../insights/types";
import { errorText, gapsApi, gapsKeys } from "./api";
import { checkText, ownWordsNote, stateText } from "./originWords";

const REASON_WORDS: Record<OriginCandidate["reason"], string> = {
  identical_bytes: "Identical files",
  repeated_attachment: "Repeated attachment",
  quoted_message: "Quoted or forwarded email",
  same_family: "Same family",
  similar_text: "Similar text",
};

/** How far the background check has come, with a way to run it now. */
export function OriginCheckLine({ code, onFinished }: { code: string; onFinished: () => void }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const check = useQuery({
    queryKey: gapsKeys.originCheck(code),
    queryFn: () => gapsApi.originCheck(code),
    refetchInterval: (q) => (q.state.data && q.state.data.checked < q.state.data.total ? 5000 : false),
  });
  const start = useMutation({
    mutationFn: () => gapsApi.startOriginCheck(code),
    onSuccess: (data) => qc.setQueryData(gapsKeys.originCheck(code), data),
    onError: (e: Error) => message.error(errorText(e, "check")),
  });
  const waiting = !!check.data && check.data.checked < check.data.total;
  const before = useRef(false);
  useEffect(() => {
    if (before.current && !waiting) onFinished();
    before.current = waiting;
  }, [waiting, onFinished]);
  if (!check.data) return null;
  return (
    <div className="an-pad an-note" role="status">
      {checkText(check.data)}{" "}
      {waiting && (
        <Button size="small" loading={start.isPending} onClick={() => start.mutate()}>
          Check now
        </Button>
      )}
    </div>
  );
}

function Side({ passage, side }: { passage: OriginPassage; side: "left" | "right" }) {
  return (
    <p className="gp-origin-quote">
      {passage.segments.map((s, n) =>
        s.kind === "equal" || !s[side].trim() ? s[side] : <mark key={n} className="gp-origin-change">{s[side]}</mark>,
      )}
    </p>
  );
}

function Comparison({ code, c }: { code: string; c: OriginCandidate }) {
  const compare = useQuery({
    queryKey: [...gapsKeys.origins(code), "compare", c.key],
    queryFn: ({ signal }) => gapsApi.compareOrigin(code, c.key, signal),
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });
  if (compare.isPending) return <Skeleton active />;
  if (compare.isError) return <Alert type="error" showIcon title={errorText(compare.error, "passages")} />;
  const { items, passages } = compare.data;
  const note = ownWordsNote(compare.data);
  return (
    <div>
      {passages.length === 0 && <p className="an-note">The passages are no longer available. The next check will look again.</p>}
      {passages.map((p, n) => (
        <div key={n} className="gp-origin-passage">
          <div className="gp-origin-columns">
            {(["left", "right"] as const).map((side, i) => (
              <section key={side} aria-label={`${items[i].label}, passage ${n + 1}`}>
                <RefLink to={p.hrefs[i]} title={`Open ${items[i].label}`}>
                  <span className="id">{items[i].label}</span>
                  {p.pages[i] ? ` p. ${p.pages[i]}` : ""}
                </RefLink>
                <Side passage={p} side={side} />
              </section>
            ))}
          </div>
          <p className="an-note">
            {p.same ? "Same words on both sides." : "Different words are underlined."}
            {p.shortened ? " Long passage: only the beginning is shown." : ""}
          </p>
        </div>
      ))}
      <p className="an-note">Line breaks and quote marks are left out here. Open an item to see it as it is.</p>
      {note && <p className="gp-basis">{note}</p>}
    </div>
  );
}

/** One possible common origin: what was found, the passages side by side, and the person's answer. */
export function OriginSuggestion({ code, c, focused, onChanged, onError }: {
  code: string;
  c: OriginCandidate;
  focused: boolean;
  onChanged: () => void;
  onError: (e: Error) => void;
}) {
  const { modal } = AntApp.useApp();
  const [open, setOpen] = useState(focused);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (focused) ref.current?.scrollIntoView({ block: "nearest" });
  }, [focused]);
  const decide = useMutation({
    mutationFn: (v: { answer: "same" | "separate"; confirmed?: boolean }) => gapsApi.decideOrigin(code, { key: c.key, ...v }),
    onSuccess: onChanged,
    onError: (e: Error) => {
      if (e instanceof ApiError && e.data?.code === "confirm_join") {
        modal.confirm({
          title: "Count all of these as one source?",
          content: e.message,
          okText: "Count as one source",
          onOk: () => decide.mutate({ answer: "same", confirmed: true }),
        });
        return;
      }
      onError(e);
      if (e instanceof ApiError && e.data?.code === "reference_changed") onChanged();
    },
  });
  const settled = c.counted_once || (!!c.group && c.group_status !== "proposed");
  return (
    <div ref={ref} className={`gp-block${focused ? " gp-focus" : ""}`} data-candidate={c.key} aria-current={focused ? "true" : undefined}>
      <div className="gp-block-head">
        <span className="gp-block-title">{settled ? "" : "Suggested: "}{REASON_WORDS[c.reason] ?? c.reason}</span>
        {focused && <span className="cl-meta"> · selected</span>}
      </div>
      <p className="gp-basis">{c.message}</p>
      <ul className="gp-members" aria-label="Items">
        {c.items.map((i) => (
          <li key={i.id}>
            <div className="gp-member-text"><span className="id">{i.label}</span> {i.title}</div>
          </li>
        ))}
      </ul>
      <div className="gp-block-meta">
        <span className="gp-origin-state">
          {settled ? <CheckOutlined aria-hidden /> : <QuestionCircleOutlined aria-hidden />} {stateText(c)}
        </span>
      </div>
      {open && c.comparable && <Comparison code={code} c={c} />}
      <div className="an-actions">
        {c.comparable && (
          <Button size="small" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "Hide passages" : "Compare passages"}
          </Button>
        )}
        {!settled && (
          <>
            <Button size="small" disabled={decide.isPending} onClick={() => decide.mutate({ answer: "same" })}>Same source</Button>
            <Button size="small" disabled={decide.isPending} onClick={() => decide.mutate({ answer: "separate" })}>Separate sources</Button>
          </>
        )}
      </div>
    </div>
  );
}
