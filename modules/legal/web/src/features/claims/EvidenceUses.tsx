import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp } from "antd";
import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api, type Side } from "@caseorg/api-client/api";
import { useSourceParams } from "@caseorg/viewers/SourcePane";
import { refreshPassageLinks } from "@caseorg/viewers/pdf/passageLinks";
import { deleteUse, DIRECTIONS, type Direction } from "@caseorg/viewers/pdf/types";
import { directionWords, passages } from "./claimWords";
import { EvidenceUseRow } from "./EvidenceUseRow";
import type { UseWithPaper } from "./legalApi";
import { Dot, TextAction } from "./ui";

/** Passages shown on each side before "Show all". */
const FIRST = 3;

interface Props {
  code: string;
  localId: string;
  uses: UseWithPaper[];
  /** The side that brings the claim: decides whether a supporting passage helps or hurts. */
  side?: Side;
}

export function locatorOf(u: { locator_label?: string; page_start: number | null; page_end: number | null }) {
  return (
    u.locator_label ?? `PDF p. ${u.page_start}${u.page_end && u.page_end !== u.page_start ? `–${u.page_end}` : ""}`
  );
}

/** "Open at p. 5". A transcript's stored page is not a page anyone can turn to, so its lines are named instead. */
export function openWords(u: Parameters<typeof locatorOf>[0]) {
  if (!u.page_start) return "Open passage";
  const lines = /^TR-\S+ \d/.test(u.locator_label ?? "");
  return lines ? `Open ${u.locator_label}` : `Open at p. ${u.page_start}`;
}

/** Evidence tab: the passages for the claim beside those against it, then the ones kept for context. */
export function EvidenceUses({ code, localId, uses, side }: Props) {
  const src = useSourceParams();
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const [showAll, setShowAll] = useState<Partial<Record<Direction, boolean>>>({});
  const [showContext, setShowContext] = useState(false);
  const openHere = (u: UseWithPaper) =>
    src.open({ label: u.label, v: u.version, page: u.page_start ?? 1, anchor: u.anchor_id });
  // ?use=ID (from Inbox → AI suggestions → Created record) opens that linked passage once and scrolls to it.
  const [params, setParams] = useSearchParams();
  const target = Number(params.get("use")) || null;
  const scrollTo = useRef<number | null>(null);
  const handled = useRef<number | null>(null);
  useEffect(() => {
    if (!target || handled.current === target) return;
    handled.current = target;
    const u = uses.find((x) => x.id === target);
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.delete("use");
        if (u) {
          next.set("source", u.label);
          next.set("v", String(u.version));
          next.set("page", String(u.page_start ?? 1));
          next.set("anchor", String(u.anchor_id));
        }
        return next;
      },
      { replace: true },
    );
    if (u) scrollTo.current = u.id;
    else message.info("The linked passage you opened has since been removed.");
  }, [target, uses, setParams, message]);
  useEffect(() => {
    if (scrollTo.current == null) return;
    document.querySelector(`[data-use-id="${scrollTo.current}"]`)?.scrollIntoView({ block: "center" });
    scrollTo.current = null;
  });
  const proposeCredit = useMutation({
    mutationFn: (id: number) => api<{ local_id: string }>(`proceedings/${code}/analysis/suggestions/rules`, {
      method: "POST", body: JSON.stringify({ claim: localId, use_id: id }),
    }),
    onSuccess: ({ local_id }) => {
      void qc.invalidateQueries({ queryKey: ["inbox-suggestions", code] });
      navigate(`/c/${code}/analysis/suggestions?status=all&sel=${local_id}`);
    },
    onError: (e: Error) => message.error(e.message),
  });
  const remove = useMutation({
    mutationFn: (use: UseWithPaper) => deleteUse(code, use.id),
    onSuccess: async (_, use) => {
      await refreshPassageLinks(qc, code, use);
      message.success("Link removed");
    },
    onError: (e: Error) => message.error(e.message),
  });

  if (uses.length === 0) {
    return (
      <div className="cl-empty">
        No evidence linked yet. Open a source, select a passage, then choose <b>Link to claim</b>.
      </div>
    );
  }

  const open = (u: UseWithPaper) => src.anchor === u.anchor_id && src.label === u.label;
  const row = (u: UseWithPaper) => (
    <EvidenceUseRow
      key={u.id}
      code={code}
      localId={localId}
      use={u}
      isOpen={open(u)}
      onOpen={() => openHere(u)}
      onRemove={() => remove.mutate(u)}
      onProposeCredit={u.proposition && u.ledger_row ? () => proposeCredit.mutate(u.id) : undefined}
      proposing={proposeCredit.isPending}
    />
  );
  const words = directionWords(side);
  const group = (d: Direction) => uses.filter((u) => u.direction === d);
  const context = group("context");
  // A passage opened from elsewhere is never left folded away.
  const contextShown = showContext || context.some(open);
  return (
    <div className="cl-evidence">
      <div className="cl-both">
        {(["supports", "contradicts"] as const).map((d) => {
          const all = group(d);
          const wanted = showAll[d] || all.findIndex(open) >= FIRST;
          const shown = wanted ? all : all.slice(0, FIRST);
          return (
            <section key={d} aria-label={`${DIRECTIONS.find((x) => x.value === d)!.label} (${all.length})`}>
              <div className="cl-both-head">
                <span className={`status-chip use--${d}`}>{words[d]}</span>
                <span className="cl-meta">{all.length ? passages(all.length) : "None linked"}</span>
                {all.length > FIRST && (
                  <TextAction className="cl-link" aria-expanded={wanted} onClick={() => setShowAll({ ...showAll, [d]: !wanted })}>
                    {wanted ? "Show fewer" : "Show all"}
                  </TextAction>
                )}
              </div>
              {shown.map(row)}
            </section>
          );
        })}
      </div>
      {context.length > 0 && (
        <section aria-label={`Context (${context.length})`}>
          <div className="cl-context">
            <Dot kind="context" />
            <TextAction className="cl-link" aria-expanded={contextShown} onClick={() => setShowContext(!contextShown)}>
              {passages(context.length)} for context only
            </TextAction>
          </div>
          {contextShown && <div className="cl-both">{context.map(row)}</div>}
        </section>
      )}
    </div>
  );
}
