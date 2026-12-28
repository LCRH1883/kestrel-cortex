import { InfoCircleOutlined } from "@caseorg/ui/icons";
import { useQueryClient } from "@tanstack/react-query";
import { Button, Input, Skeleton } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { EmptyState } from "@caseorg/ui/shell/parts";
import type { AuthorityDetail } from "../types";
import type { CitePlace } from "./citing";
import { OlderCopyNotice } from "./CompareCopy";
import { copyWords, countWords, FEW_TO_CHECK, isNumbered, notFoundWords, numberOf } from "./decisionKeys";
import { DecisionList, type DecisionListHandle } from "./DecisionList";
import { GetText } from "./GetText";
import type { NumberChecks } from "./numberChecks";
import { useDecision, type DecisionPiece } from "./types";
import "./decision.css";

/** The whole decision from its saved copy, with the court's paragraph numbers in the margin. Read only. */
export function DecisionText({ code, a, para, checks, onCheck, onCite, onPin, onUseFile }: {
  code: string;
  a: AuthorityDetail;
  /** A link asked for this paragraph (?para=15, or 15-17). */
  para?: string;
  checks: NumberChecks;
  /** An unsure number was pressed: show the panel that asks for it. */
  onCheck: () => void;
  /** Cite what was pressed or selected: show the form. */
  onCite: (p: Omit<CitePlace, "id">) => void;
  onPin: (id: number) => void;
  onUseFile: () => void;
}) {
  const qc = useQueryClient();
  const q = useDecision(code, a.id);
  const list = useRef<DecisionListHandle>(null);
  const [note, setNote] = useState("");
  const [seen, setSeen] = useState(-1);
  const first = q.data?.pages[0];
  const pieces = useMemo(() => q.data?.pages.flatMap((p) => p.paragraphs) ?? [], [q.data]);
  const scope = `${a.id}:${first?.run_id}`;
  const typed = checks.typedIn(scope);

  // The copy was read again between two parts of the text: they do not belong together, so start over.
  const mixed = q.data?.pages.some((p) => p.run_id !== first?.run_id);
  useEffect(() => {
    if (mixed) void qc.resetQueries({ queryKey: ["authority", code, a.id, "text"] });
  }, [mixed, qc, code, a.id]);

  /** The first piece that fits, loading more of the decision until it is found. */
  async function find(fits: (p: DecisionPiece, i: number) => boolean) {
    let data = q.data, more = q.hasNextPage;
    for (;;) {
      const all = data?.pages.flatMap((p) => p.paragraphs) ?? [];
      const at = all.findIndex(fits);
      if (at >= 0 || !more) return { piece: all[at] as DecisionPiece | undefined, at, all };
      const next = await q.fetchNextPage();
      if (next.isError) throw next.error;
      ({ data, hasNextPage: more } = next);
    }
  }

  async function goToNumber(wanted: string) {
    const n = wanted.trim().replace(/^(paras?\.?|¶)\s*/i, "");
    if (!n || !first) return;
    try {
      const { piece } = await find((p) => numberOf(p, typed) === n);
      setNote(piece ? "" : notFoundWords(n, first));
      if (piece) list.current?.goTo(piece.key);
    } catch {
      setNote("Could not load more of the text. Try again.");
    }
  }

  async function goToUnsure() {
    const unsure = (p: DecisionPiece) => p.state === "check" && !typed[p.key];
    try {
      let hit = await find((p, i) => i > seen && unsure(p));
      if (!hit.piece) hit = await find(unsure); // round again from the start
      setSeen(hit.at);
      if (hit.piece) list.current?.goTo(hit.piece.key);
    } catch {
      setNote("Could not load more of the text. Try again.");
    }
  }

  async function goToLast() {
    const { all } = await find(() => false).catch(() => ({ all: pieces }));
    const last = all.filter(isNumbered).at(-1);
    if (last) list.current?.goTo(last.key);
  }

  const wentTo = useRef("");
  const ready = !!first && pieces.length > 0;
  useEffect(() => {
    if (!para || !ready || wentTo.current === para) return;
    wentTo.current = para;
    void goToNumber(para.split("-")[0]);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once for each paragraph a link asks for
  }, [para, ready]);

  if (q.isPending) return <div className="au-pad"><Skeleton active /></div>;
  if (!first) {
    return (
      <EmptyState title="Could not load the text" actions={<Button onClick={() => void q.refetch()}>Try again</Button>}>{q.error?.message}</EmptyState>
    );
  }
  if (first.state === "no_copy") {
    return <GetText code={code} a={a} onUseFile={onUseFile} />;
  }
  if (first.state === "hidden") {
    return <EmptyState title={`The copy is not available in ${code}`}>What you saved about this decision is still under Your pinpoints.</EmptyState>;
  }
  const copy = first.copy!;
  const open = readerUrl(code, copy.label, copy.version);
  if (first.state === "not_ready") {
    return first.reading === "waiting"
      ? <div role="status"><EmptyState title="Reading the copy…">The text shows here when {copy.label} has been read.</EmptyState></div>
      : (
        <EmptyState title="The app could not read this copy" actions={<Button href={open}>Open {copy.label} in the reader</Button>}>
          There is no text to show. You can still look at the file itself.
        </EmptyState>
      );
  }

  const numbered = first.state !== "none";
  const { read = 0, check = 0 } = first.counts ?? {};
  const left = check - Object.keys(typed).length;
  return (
    <article className="dt">
      <header className="dt-head">
        <div className="dt-head-row">
          <h2 className="au-read-title" title={a.style_of_cause}><i>{a.style_of_cause}</i></h2>
          {numbered && (
            <Input className="dt-goto" placeholder="Go to paragraph" aria-label="Go to paragraph" aria-describedby="dt-note"
              onChange={() => note && setNote("")} onPressEnter={(e) => {
                e.preventDefault(); // or the same key press would also open the menu of the number it lands on
                void goToNumber(e.currentTarget.value);
              }} />
          )}
        </div>
        <p className="au-read-sub">
          {(a.neutral_citation || a.reporter_citation) && <span className="mono">{a.neutral_citation || a.reporter_citation}</span>}
          <span>{countWords(first)}</span>
          <span>
            {copyWords(copy)} <RefLink className="id" to={open} title={`Open ${copy.label} in the reader`}>{copy.label}</RefLink>
            {copy.latest_version > 1 && ` version ${copy.version}`}
          </span>
        </p>
        <p id="dt-note" className="dt-note" role="status">{note}</p>
      </header>
      <div className="dt-body">
        <OlderCopyNotice code={code} a={a} />
        {!numbered && (
          <p className="dt-line">
            <InfoCircleOutlined aria-hidden />
            <span><b>This copy has no paragraph numbers.</b> Select the words you need, then type the page printed in the law report. The pages here are the file’s own.</span>
          </p>
        )}
        {numbered && check > FEW_TO_CHECK && (
          <p className="dt-line">
            <InfoCircleOutlined aria-hidden />
            <span>
              {left > 0 ? `${left} of ${read + check} numbers need a look. They are marked “?”.` : "You typed every number that needed a look."}{" "}
              {left > 0 && <Button type="link" size="small" className="au-inline-btn" onClick={() => void goToUnsure()}>{seen < 0 ? "Go to the first" : "Go to the next"}</Button>}
            </span>
          </p>
        )}
        <DecisionList ref={list} code={code} authorityId={a.id} answer={first} pieces={pieces} typed={typed}
          hasMore={q.hasNextPage} onMore={() => void q.fetchNextPage()} onLast={() => void goToLast()} onPin={onPin}
          onCheck={(piece) => { checks.ask({ scope, piece, copy, runId: first.run_id! }); onCheck(); }}
          onCite={(at) => onCite({ ...at, authorityId: a.id, scope, runId: first.run_id!, copy })} />
        {q.hasNextPage && <More loading={q.isFetchingNextPage} failed={q.isFetchNextPageError} onMore={() => void q.fetchNextPage()} />}
      </div>
    </article>
  );
}

/** The next part of a long decision loads by itself when the reader nears the end; the button is there if it does not. */
function More({ loading, failed, onMore }: { loading: boolean; failed: boolean; onMore: () => void }) {
  const at = useRef<HTMLDivElement>(null);
  const more = useRef(onMore);
  more.current = onMore;
  useEffect(() => {
    if (loading || failed || !at.current) return;
    const watch = new IntersectionObserver((e) => { if (e.some((x) => x.isIntersecting)) more.current(); }, { rootMargin: "800px" });
    watch.observe(at.current);
    return () => watch.disconnect();
  }, [loading, failed]);
  return (
    <div ref={at} className="dt-more">
      <Button loading={loading} onClick={onMore}>{failed ? "Could not load more. Try again" : "Show more of the decision"}</Button>
    </div>
  );
}
